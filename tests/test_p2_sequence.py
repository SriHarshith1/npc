import math

from sim.models import BotParams
from sim.p2_sequence import randomised, run_sequence


def test_nominal_sequence_passes():
    r = run_sequence(BotParams(), (0.002, 0.001, math.radians(2)))
    assert r.latched and r.folded and r.rested and r.released


def test_latch_actually_holds_and_release_actually_frees():
    r = run_sequence()
    assert r.held_lift < 0.001  # latched: the lift barely moves B
    assert r.lift_height > 0.02  # released: the same lift carries B away


def test_p2_gate_20_of_20():
    assert all(r.success for r in randomised(20, seed=0))


def test_ramped_fold_loads_latch_less_than_step():
    step = run_sequence(ramp=0.0)
    ramped = run_sequence(ramp=1.0)
    assert ramped.fold_moment < 0.6 * step.fold_moment
