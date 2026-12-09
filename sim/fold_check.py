"""Run the hinge-box and two-bot fold checks in MuJoCo and print the results.

    python -m sim.fold_check              # nominal fold + hinge box
    python -m sim.fold_check --trials 20  # plus randomised mass/friction trials (±20%)
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, replace

import mujoco
import numpy as np

from sim.models import BotParams, fold_pair_xml, hinge_box_xml, load

TOLERANCE = math.radians(5)  # a fold counts as done within 5° of the target


@dataclass
class FoldResult:
    final_angle: float  # rad
    time_to_target: float | None  # s, first time within TOLERANCE; None if never
    peak_torque: float  # N·m, largest |servo torque| seen
    saturated_fraction: float  # share of steps the servo was at its torque limit

    @property
    def success(self) -> bool:
        return self.time_to_target is not None

    def describe(self) -> str:
        t = f"{self.time_to_target:.2f} s" if self.success else "never"
        return (
            f"final {math.degrees(self.final_angle):6.1f}°, reached in {t}, "
            f"peak torque {self.peak_torque * 1000:.1f} mN·m, "
            f"at limit {self.saturated_fraction:.0%} of the time"
        )


def run_to(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    target: float,
    duration: float = 2.0,
    joint: int = 0,
    actuator: int = 0,
) -> FoldResult:
    """Command the servo to ``target`` and step for ``duration`` seconds."""
    limit = model.actuator_forcerange[actuator, 1]
    qadr = model.jnt_qposadr[joint]
    data.ctrl[actuator] = target
    steps = int(duration / model.opt.timestep)
    peak, at_limit, reached = 0.0, 0, None
    for i in range(steps):
        mujoco.mj_step(model, data)
        f = abs(data.actuator_force[actuator])
        peak = max(peak, f)
        at_limit += f >= 0.999 * limit
        if reached is None and abs(data.qpos[qadr] - target) < TOLERANCE:
            reached = (i + 1) * model.opt.timestep
    return FoldResult(float(data.qpos[qadr]), reached, peak, at_limit / steps)


def fold(p: BotParams = BotParams(), duration: float = 2.0) -> FoldResult:
    """Fold bot B 180° over bot A from flat."""
    model, data = load(fold_pair_xml(p))
    return run_to(model, data, math.pi, duration)


def hinge_box_cycle() -> tuple[FoldResult, FoldResult]:
    """P0 gate: open the lid to 90°, then close it again."""
    model, data = load(hinge_box_xml())
    opened = run_to(model, data, math.pi / 2, 1.0)
    closed = run_to(model, data, 0.0, 1.0)
    return opened, closed


def randomised_trials(n: int, spread: float = 0.2, seed: int = 0) -> list[tuple[BotParams, FoldResult]]:
    """Fold ``n`` times with mass and friction each scaled by U(1-spread, 1+spread)."""
    rng = np.random.default_rng(seed)
    base = BotParams()
    out = []
    for _ in range(n):
        p = replace(
            base,
            mass=base.mass * rng.uniform(1 - spread, 1 + spread),
            friction=base.friction * rng.uniform(1 - spread, 1 + spread),
        )
        out.append((p, fold(p)))
    return out


def min_fold_torque(p: BotParams = BotParams(), duration: float = 3.0, iters: int = 14) -> float:
    """Smallest servo stall torque that still completes the fold, by bisection (N·m).

    Speed is held at the MG90S figure, so damping scales with the torque.
    """
    lo, hi = 0.0, p.stall_torque
    if not fold(p, duration).success:
        return math.inf
    for _ in range(iters):
        mid = (lo + hi) / 2
        if fold(replace(p, stall_torque=mid), duration).success:
            hi = mid
        else:
            lo = mid
    return hi


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trials", type=int, default=0, help="randomised fold trials to run")
    args = ap.parse_args()

    opened, closed = hinge_box_cycle()
    print("P0 hinge box")
    print(f"  open to 90°:  {opened.describe()}")
    print(f"  close to 0°:  {closed.describe()}")

    p = BotParams()
    print("\nTwo-bot fold, nominal bot")
    print(f"  bot: {p.side * 100:.0f} cm side, {p.thickness * 1000:.0f} mm thick, {p.mass * 1000:.0f} g")
    print(f"  static torque needed (m·g·r): {p.static_fold_torque * 1000:.1f} mN·m")
    print(f"  MG90S stall torque:           {p.stall_torque * 1000:.1f} mN·m "
          f"(margin {p.stall_torque / p.static_fold_torque:.1f}x)")
    print(f"  sim: {fold(p).describe()}")
    need = min_fold_torque(p)
    print(f"  weakest servo that still folds in sim: {need * 1000:.1f} mN·m "
          f"(MG90S has {p.stall_torque / need:.1f}x that)")

    if args.trials:
        results = randomised_trials(args.trials)
        ok = sum(r.success for _, r in results)
        worst = max(r.peak_torque for _, r in results)
        print(f"\nRandomised trials (mass, friction ±20%): {ok}/{len(results)} folds succeeded, "
              f"worst peak torque {worst * 1000:.1f} mN·m")


if __name__ == "__main__":
    main()
