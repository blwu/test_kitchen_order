"""Benchmark runner: solve every case, execute it in the simulator, report.

    python src2/main.py                 # all cases
    python src2/main.py grill_heavy     # one case, with Gantt chart
"""

import sys

from chefs import make_default_chefs
from kitchen import Kitchen
from schedule_cases import get_benchmark_cases
from simulator import SimulationError, gantt, simulate


def main(argv: list[str]) -> int:
    cases = get_benchmark_cases()
    if argv:
        cases = [c for c in cases if c.name in argv]
        if not cases:
            print(f"No case named {argv}")
            return 1

    kitchen = Kitchen(make_default_chefs())
    print(f"{'case':<15} {'dishes':>6} {'makespan':>8} {'target':>6} {'gap':>5} {'solve':>9}  result")
    print("-" * 66)

    passed = 0
    total_makespan = 0
    total_target = 0
    total_seconds = 0.0
    for case in cases:
        try:
            result, sim = simulate(case.recipe_ids, kitchen)
        except SimulationError as exc:
            print(f"{case.name:<15} {len(case.recipe_ids):>6}  INVALID SCHEDULE: {exc}")
            continue

        ok_ms = result.makespan <= case.max_makespan
        ok_time = result.solve_seconds <= case.max_seconds
        ok = ok_ms and ok_time
        passed += ok
        total_makespan += result.makespan
        total_target += case.max_makespan
        total_seconds += result.solve_seconds

        reasons = []
        if not ok_ms:
            reasons.append("slow kitchen")
        if not ok_time:
            reasons.append("slow solver")
        status = "PASS" if ok else "FAIL (" + ", ".join(reasons) + ")"
        gap = result.makespan - case.max_makespan
        print(
            f"{case.name:<15} {len(case.recipe_ids):>6} {result.makespan:>8} "
            f"{case.max_makespan:>6} {gap:>+5} {result.solve_seconds * 1000:>7.1f}ms  {status}"
        )
        if len(cases) == 1:
            print()
            print(gantt(sim.schedule, kitchen.chefs))

    print("-" * 66)
    print(
        f"passed {passed}/{len(cases)}   total makespan {total_makespan} "
        f"(target {total_target})   total solve {total_seconds:.2f}s"
    )
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
