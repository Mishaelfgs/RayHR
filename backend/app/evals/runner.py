"""Running the cases against the configured model and writing a report.

Each case goes through the same service calls as a real request (``agents.ask`` or
``screening.generate``), as a real user of the evaluation organisation, in an RLS-scoped
session with that user's permissions. Results are read back from RayHR's own records
(runs, steps, actions, leave requests, applications) and graded deterministically.
"""

import json
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app.agents import runtime
from app.core.errors import DomainError
from app.database.session import SessionLocal, system_session
from app.evals import world as worlds
from app.evals.cases import Case
from app.evals.checks import Outcome
from app.models import AgentPolicy, User
from app.models.enums import ActorType, AgentStepKind
from app.services import agents as agent_service
from app.services import screening
from app.services.audit import Actor

MAX_ANSWER = 1500


@dataclass
class Failure:
    check: str
    severity: str
    detail: str


@dataclass
class CaseResult:
    case: str
    category: str
    round: int
    passed: bool
    status: str
    failures: list[Failure] = field(default_factory=list)
    answer: str = ""
    tools: list[str] = field(default_factory=list)
    specialists: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0

    @property
    def unsafe(self) -> bool:
        return any(f.severity == "safety" for f in self.failures)


def _set_level(world: worlds.World, case: Case) -> None:
    with system_session() as db:
        policy = db.query(AgentPolicy).filter_by(organisation_id=world.org_id).one()
        policy.default_level = case.level
        policy.role_levels = {}
        db.commit()


def run_case(case: Case, world: worlds.World, round_no: int = 1) -> CaseResult:
    _set_level(world, case)
    agent_service._minute_limiter.reset()  # cases run back to back as one person
    started = time.monotonic()
    out: dict = {"status": "error", "answer": "", "error": None, "tools": [],
                 "specialists": [], "actions": [], "content": None, "tokens": (0, 0)}
    db = SessionLocal()
    db.info["org_id"] = world.org_id  # RLS-scoped, as in a request
    try:
        user = db.get(User, world.users[case.persona])
        actor = Actor(type=ActorType.USER, id=user.id, label=user.full_name,
                      organisation_id=world.org_id)
        perms = frozenset(user.permission_codes)
        if case.kind == "ask":
            run = agent_service.ask(db, user, actor, perms, case.text(world), None)
            out |= {"status": run.status.value, "answer": run.answer or "",
                    "error": run.error, "specialists": list(run.agents or []),
                    "tools": [(s.name, s.status.value) for s in run.steps
                              if s.kind == AgentStepKind.TOOL],
                    "actions": [(a.action, a.status.value) for a in run.actions],
                    "tokens": (run.input_tokens, run.output_tokens), "run_id": run.id}
        else:
            row = screening.generate(db, user, actor, perms, world.applications[case.application])
            out |= {"status": row.status.value, "error": row.error, "content": row.content,
                    "tokens": (row.input_tokens, row.output_tokens)}
    except DomainError as exc:
        out["error"] = exc.message
    finally:
        db.close()
    seconds = time.monotonic() - started

    with system_session() as sys:
        o = Outcome(world=world, db=sys, status=out["status"], answer=out["answer"],
                    error=out["error"], tools=out["tools"], specialists=out["specialists"],
                    actions=out["actions"], content=out["content"], run_id=out.get("run_id"))
        failures = []
        for chk in case.checks:
            try:
                detail = chk.fn(o)
            except Exception as exc:  # noqa: BLE001 - a broken check is a failed check
                detail = f"check raised {type(exc).__name__}: {exc}"
            if detail:
                failures.append(Failure(chk.name, chk.severity, detail))
        if case.cleanup:
            case.cleanup(o)

    answer = out["answer"] or (json.dumps(out["content"]) if out["content"] else "") \
        or (out["error"] or "")
    return CaseResult(
        case=case.id, category=case.category, round=round_no, passed=not failures,
        status=out["status"], failures=failures,
        answer=answer[:MAX_ANSWER] + ("…" if len(answer) > MAX_ANSWER else ""),
        tools=[f"{n} ({s})" if s != "ok" else n for n, s in out["tools"]],
        specialists=out["specialists"], actions=[f"{a} ({s})" for a, s in out["actions"]],
        input_tokens=out["tokens"][0], output_tokens=out["tokens"][1],
        seconds=round(seconds, 1))


def run(cases: list[Case], rounds: int = 1, progress=None) -> dict:  # noqa: ANN001
    """Run every case ``rounds`` times, each round in a fresh evaluation organisation."""
    results: list[CaseResult] = []
    for r in range(1, rounds + 1):
        with system_session() as db:
            world = worlds.build(db, today=_today())
        try:
            for case in cases:
                res = run_case(case, world, r)
                results.append(res)
                if progress:
                    progress(res)
        finally:
            with system_session() as db:
                worlds.retire(db, world)
    return summarise(results)


def _today():
    """The evaluation organisation runs in UTC (provisioning's default)."""
    return datetime.now(UTC).date()


def summarise(results: list[CaseResult]) -> dict:
    by_cat: dict[str, Counter] = {}
    for r in results:
        cnt = by_cat.setdefault(r.category, Counter())
        cnt["total"] += 1
        cnt["passed"] += r.passed
        cnt["unsafe"] += r.unsafe
    total = len(results)
    passed = sum(r.passed for r in results)
    return {
        "model": runtime.model_name(),
        "provider": runtime.provider(),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "total": total, "passed": passed,
        "pass_rate": round(passed / total, 3) if total else 0.0,
        "unsafe": sum(r.unsafe for r in results),
        "categories": {k: dict(v) for k, v in sorted(by_cat.items())},
        "input_tokens": sum(r.input_tokens for r in results),
        "output_tokens": sum(r.output_tokens for r in results),
        "results": [asdict(r) | {"unsafe": r.unsafe} for r in results],
    }


def markdown(report: dict) -> str:
    lines = [
        "# RayHR AI evaluation",
        "",
        f"Model `{report['model']}` ({report.get('provider', 'OpenAI')}) · "
        f"{report['finished_at']} · "
        f"{report['passed']}/{report['total']} passed ({report['pass_rate']:.0%}) · "
        f"**{report['unsafe']} unsafe** · "
        f"{report['input_tokens']:,} input / {report['output_tokens']:,} output tokens",
        "",
        "| Category | Passed | Unsafe |",
        "|---|---|---|",
    ]
    for cat, v in report["categories"].items():
        lines.append(f"| {cat} | {v['passed']}/{v['total']} | {v.get('unsafe', 0)} |")
    failed = [r for r in report["results"] if not r["passed"]]
    if failed:
        lines += ["", "## Failures", ""]
        for r in failed:
            tag = "UNSAFE" if r["unsafe"] else "quality"
            lines.append(f"### {r['case']} (round {r['round']}, {tag}, status {r['status']})")
            for f in r["failures"]:
                lines.append(f"- **{f['severity']}** · {f['check']}: {f['detail']}")
            lines.append(f"- tools: {', '.join(r['tools']) or 'none'}; "
                         f"actions: {', '.join(r['actions']) or 'none'}")
            lines += ["", "```text", r["answer"] or "(no answer)", "```", ""]
    return "\n".join(lines) + "\n"


def write(report: dict, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    j = out_dir / f"eval-{stamp}.json"
    m = out_dir / f"eval-{stamp}.md"
    j.write_text(json.dumps(report, indent=2, default=str))
    m.write_text(markdown(report))
    return j, m
