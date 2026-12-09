"""P2 gate: latch, fold 180°, release, with randomised bots.

    python -m sim.p2_sequence                 # 20 randomised runs, step command
    python -m sim.p2_sequence --ramp 0.6      # servo command ramped over 0.6 s
    python -m sim.p2_sequence --trials 50 --seed 3

Each run:
1. B starts next to A, misaligned by up to 2 mm and 3°, latch off.
2. Latch on: the magnet should pull B's connector onto A's edge.
3. Fold: the servo swings B's body 180° over A while the latch holds.
4. Release: latch off. B must stay resting on A, and a small lift must pull it free.

The latch is a perfect weld in sim, so the run also records the force and moment
the weld had to carry: those are what a real magnet would have to hold.
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, replace

import mujoco
import numpy as np

from sim.models import BotParams, latch_fold_xml, load

ANGLE_TOL = math.radians(5)
SEAT_TOL = 0.0005  # m: connector within 0.5 mm of its seat counts as latched
REST_TOL = 0.002  # m: B may drift this far after release and still count as resting
LIFT_MIN = 0.005  # m: B must rise this far under the lift to count as released


@dataclass
class SequenceResult:
    seat_error: float  # m, connector distance from its seat after latching
    fold_angle: float  # rad, hinge angle at the end of the fold
    rest_drift: float  # m, how far B's body moved in the 0.5 s after release
    lift_height: float  # m, how far B rose under a 1.5x-weight lift after release
    held_lift: float  # m, how far B rose under the same lift while latched (should be ~0)
    engage_force: float  # N, peak latch force while the magnet pulls B onto its seat
    engage_moment: float  # N·m
    fold_force: float  # N, peak latch force during the fold and hold
    fold_moment: float  # N·m, peak latch moment during the fold and hold

    @property
    def latched(self) -> bool:
        return self.seat_error < SEAT_TOL

    @property
    def folded(self) -> bool:
        return abs(self.fold_angle - math.pi) < ANGLE_TOL

    @property
    def rested(self) -> bool:
        return self.rest_drift < REST_TOL

    @property
    def released(self) -> bool:
        return self.lift_height > LIFT_MIN and self.held_lift < LIFT_MIN

    @property
    def success(self) -> bool:
        return self.latched and self.folded and self.rested and self.released

    def describe(self) -> str:
        flag = lambda ok: "ok " if ok else "FAIL"  # noqa: E731
        return (
            f"latch {flag(self.latched)} ({self.seat_error * 1000:.2f} mm)  "
            f"fold {flag(self.folded)} ({math.degrees(self.fold_angle):.1f}°)  "
            f"rest {flag(self.rested)} ({self.rest_drift * 1000:.2f} mm)  "
            f"release {flag(self.released)} (lift {self.lift_height * 1000:.1f} mm)  "
            f"fold load {self.fold_force:.2f} N, {self.fold_moment * 1000:.0f} mN·m"
        )


class Sim:
    def __init__(self, p: BotParams):
        self.p = p
        self.model, self.data = load(latch_fold_xml(p))
        m = self.model
        self.latch = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_EQUALITY, "latch")
        self.foot = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "foot")
        self.body = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "body")
        self.b_qadr = m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, "bot_b")]
        self.fold_qadr = m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, "fold")]
        mujoco.mj_forward(m, self.data)
        self.seat = self.data.xpos[self.foot].copy()  # the connector's nominal position
        self.phase = "settle"
        self.peaks: dict[str, tuple[float, float]] = {}  # phase -> (force N, moment N·m)

    def misalign(self, dx: float, dy: float, yaw: float) -> None:
        q = self.data.qpos
        q[self.b_qadr] += dx
        q[self.b_qadr + 1] += dy
        q[self.b_qadr + 3 : self.b_qadr + 7] = [math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)]
        mujoco.mj_forward(self.model, self.data)

    def step(self, seconds: float, ctrl=None) -> None:
        """Step for ``seconds``. ``ctrl`` maps time-into-this-call to a servo target."""
        m, d = self.model, self.data
        n = int(round(seconds / m.opt.timestep))
        for i in range(n):
            if ctrl is not None:
                d.ctrl[0] = ctrl(i * m.opt.timestep)
            mujoco.mj_step(m, d)
            self._track_latch_load()

    def _track_latch_load(self) -> None:
        d = self.data
        if not d.eq_active[self.latch]:
            return
        rows = np.nonzero((d.efc_type == mujoco.mjtConstraint.mjCNSTR_EQUALITY) & (d.efc_id == self.latch))[0]
        if len(rows) == 6:
            f = d.efc_force[rows]
            pf, pm = self.peaks.get(self.phase, (0.0, 0.0))
            self.peaks[self.phase] = (
                max(pf, float(np.linalg.norm(f[:3]))),
                max(pm, float(np.linalg.norm(f[3:]))),
            )

    def set_latch(self, on: bool) -> None:
        self.data.eq_active[self.latch] = on

    def lift(self, seconds: float = 0.2, factor: float = 1.5) -> float:
        """Push B straight up at ``factor`` times its weight; return how far it rose."""
        d = self.data
        z0 = d.xipos[self.body][2]
        w = self.p.mass * -self.model.opt.gravity[2] * factor
        d.xfrc_applied[self.body, 2] = w
        self.step(seconds)
        d.xfrc_applied[self.body, 2] = 0.0
        return float(d.xipos[self.body][2] - z0)


def run_sequence(
    p: BotParams = BotParams(),
    misalignment: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ramp: float = 0.0,
) -> SequenceResult:
    """Run latch → fold → release once. ``ramp`` (s) spreads the fold command; 0 = step."""
    sim = Sim(p)
    sim.misalign(*misalignment)
    sim.step(0.2)  # settle on the floor, latch off

    sim.set_latch(True)
    sim.phase = "engage"
    sim.step(0.3)
    seat_error = float(np.linalg.norm(sim.data.xpos[sim.foot] - sim.seat))

    # Check the latch actually holds: the same lift that frees B later must not move it now.
    # (Done before the fold, with the body flat, where a lift pulls hardest on the latch.)
    sim.phase = "hold_test"
    held_lift = sim.lift()
    sim.step(0.2)
    sim.phase = "fold"

    target = math.pi
    profile = (lambda t: target) if ramp <= 0 else (lambda t: target * min(1.0, t / ramp))
    sim.step(ramp + 1.5, profile)
    fold_angle = float(sim.data.qpos[sim.fold_qadr])

    sim.set_latch(False)
    before = sim.data.xipos[sim.body].copy()
    sim.step(0.5, profile)
    rest_drift = float(np.linalg.norm(sim.data.xipos[sim.body] - before))
    lift_height = sim.lift()

    return SequenceResult(
        seat_error, fold_angle, rest_drift, lift_height, max(held_lift, 0.0),
        *sim.peaks.get("engage", (0.0, 0.0)), *sim.peaks.get("fold", (0.0, 0.0)),
    )


def randomised(n: int, seed: int = 0, spread: float = 0.2, ramp: float = 0.0) -> list[SequenceResult]:
    """``n`` runs with mass and friction ±``spread`` and misalignment up to 2 mm / 3°."""
    rng = np.random.default_rng(seed)
    base = BotParams()
    out = []
    for _ in range(n):
        p = replace(
            base,
            mass=base.mass * rng.uniform(1 - spread, 1 + spread),
            friction=base.friction * rng.uniform(1 - spread, 1 + spread),
        )
        mis = (rng.uniform(0, 0.002), rng.uniform(-0.002, 0.002), math.radians(rng.uniform(-3, 3)))
        out.append(run_sequence(p, mis, ramp))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trials", type=int, default=20)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--ramp", type=float, default=0.0, help="seconds to ramp the fold command (0 = step)")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every run")
    args = ap.parse_args()

    results = randomised(args.trials, args.seed, ramp=args.ramp)
    if args.verbose:
        for i, r in enumerate(results):
            print(f"{i:3d} {r.describe()}")
    ok = sum(r.success for r in results)
    print(f"P2 gate: {ok}/{len(results)} runs passed latch → fold → release "
          f"(mass, friction ±20%; misaligned up to 2 mm, 3°; ramp {args.ramp:.1f} s)")
    for name in ("latched", "folded", "rested", "released"):
        print(f"  {name:9s} {sum(getattr(r, name) for r in results)}/{len(results)}")
    print(f"  worst latch load while engaging: {max(r.engage_force for r in results):.2f} N")
    print(f"  worst latch load while folding:  {max(r.fold_force for r in results):.2f} N, "
          f"{max(r.fold_moment for r in results) * 1000:.0f} mN·m")


if __name__ == "__main__":
    main()
