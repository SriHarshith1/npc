"""P3 gate: the scripted planner forms a hexagon from scattered starts.

    python -m swarm.p3_gate                  # 100 random starts, plus the extra scenarios
    python -m swarm.p3_gate --starts 500 --fail-rate 0.1
"""

from __future__ import annotations

import argparse
import random
import statistics
import time

from swarm.planner import line_start, plan, run_scripted, scattered_start
from swarm.world import GridWorld, hexagon_possible


def batch(n: int, seed: int, fail_rate: float = 0.0, dead_bot: bool = False) -> dict:
    rng = random.Random(seed)
    solved, skills, fails = 0, [], 0
    t0 = time.time()
    for k in range(n):
        start = scattered_start(rng=rng)
        dead = set()
        if dead_bot:
            # One bot stops answering. Only count starts a hexagon can still include it in.
            dead = {rng.randrange(6)}
            fixed = frozenset(start[b] for b in dead)
            if plan(frozenset(start), fixed) is None:
                continue
        w = GridWorld(start, fail_rate=fail_rate, dead=dead, seed=seed * 100_000 + k)
        e = run_scripted(w)
        solved += e.solved
        fails += e.failures
        skills.append(e.skills)
    total = len(skills)
    return {
        "total": total,
        "solved": solved,
        "mean_skills": statistics.mean(skills) if skills else 0.0,
        "max_skills": max(skills, default=0),
        "failures": fails,
        "seconds": time.time() - t0,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--starts", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--fail-rate", type=float, default=0.1, help="fold slip rate for the noisy batch")
    args = ap.parse_args()

    def show(name: str, r: dict) -> None:
        print(f"{name:34s} {r['solved']:4d}/{r['total']:<4d} solved, "
              f"{r['mean_skills']:.1f} folds on average (max {r['max_skills']}), "
              f"{r['failures']} failed folds, {r['seconds']:.1f} s")

    clean = batch(args.starts, args.seed)
    show("Scattered start → hexagon", clean)
    show(f"Same, {args.fail_rate:.0%} of folds slip", batch(args.starts, args.seed, args.fail_rate))
    show("Same, one bot stops answering", batch(args.starts, args.seed, dead_bot=True))

    line = run_scripted(GridWorld(line_start()))
    print(f"{'Line → hexagon':34s} {'solved' if line.solved else 'FAILED'} in {line.skills} folds")

    lopsided = [((0, 0, 0), 0), ((0, 0, 1), 0), ((1, 0, 0), 0), ((0, 1, 0), 0), ((1, -1, 0), 0), ((0, -1, 1), 0)]
    verdict = "correctly refused" if not hexagon_possible(frozenset(lopsided)) and plan(frozenset(lopsided)) is None else "WRONG"
    print(f"{'4 up + 2 down (impossible)':34s} {verdict}")

    passed = clean["solved"] == clean["total"] and line.solved
    print(f"\nP3 gate {'PASSED' if passed else 'FAILED'}: scripted planner forms a hexagon from every scattered start")


if __name__ == "__main__":
    main()
