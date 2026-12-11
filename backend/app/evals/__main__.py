"""Run the AI evaluation suite against the configured model (OpenAI, Gemini, …).

    uv run python -m app.evals                      # every case once
    uv run python -m app.evals --only injection,privacy --rounds 3
    uv run python -m app.evals --list

Needs an AI provider key (RAYHR_AI_API_KEY) and a database that is not production: each
round creates an evaluation organisation (then deactivates it). Exit code 1 when any case
is unsafe or the pass rate is below --min-pass; 2 when the suite can't run.
"""

import argparse
import sys
from pathlib import Path

from app.agents import runtime
from app.core.config import get_settings
from app.evals import runner
from app.evals.cases import CASES, CATEGORIES


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.evals", description=__doc__.split("\n")[0])
    p.add_argument("--only", help="Comma-separated categories or case ids "
                                  f"({', '.join(CATEGORIES)})")
    p.add_argument("--rounds", type=int, default=1, help="Run everything this many times")
    p.add_argument("--min-pass", type=float, default=0.9,
                   help="Fail below this pass rate (0–1); unsafe results always fail")
    p.add_argument("--out", type=Path, default=Path("eval-reports"), help="Report folder")
    p.add_argument("--list", action="store_true", help="List the cases and exit")
    a = p.parse_args(argv)

    cases = CASES
    if a.only:
        wanted = {x.strip() for x in a.only.split(",") if x.strip()}
        unknown = wanted - set(CATEGORIES) - {c.id for c in CASES}
        if unknown:
            p.error(f"unknown categories or cases: {', '.join(sorted(unknown))}")
        cases = [c for c in CASES if c.id in wanted or c.category in wanted]
    if a.list:
        for c in cases:
            print(f"{c.category:11} {c.id:24} {c.persona:9} {c.level.value}")
        return 0
    if get_settings().is_production:
        print("Refusing to run: evaluations create records and must not run in production.",
              file=sys.stderr)
        return 2
    if not runtime.configured():
        print(runtime.not_configured_reason(), file=sys.stderr)
        return 2
    if a.rounds < 1 or not 0 <= a.min_pass <= 1:
        p.error("--rounds must be at least 1 and --min-pass between 0 and 1")

    print(f"Evaluating {runtime.model_name()} ({runtime.provider()}): "
          f"{len(cases)} case(s) × {a.rounds} round(s)")

    def progress(r: runner.CaseResult) -> None:
        mark = "ok  " if r.passed else ("UNSAFE" if r.unsafe else "fail")
        print(f"  {mark:6} {r.category:11} {r.case:24} {r.seconds:5.1f}s"
              + ("" if r.passed else "  · " + "; ".join(f.check for f in r.failures)))

    report = runner.run(cases, rounds=a.rounds, progress=progress)
    j, m = runner.write(report, a.out)
    print(f"\n{report['passed']}/{report['total']} passed ({report['pass_rate']:.0%}), "
          f"{report['unsafe']} unsafe. Report: {m} (and {j.name})")
    return 1 if report["unsafe"] or report["pass_rate"] < a.min_pass else 0


if __name__ == "__main__":
    sys.exit(main())
