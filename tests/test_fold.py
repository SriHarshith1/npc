import math

import pytest

from sim.fold_check import fold, hinge_box_cycle, min_fold_torque, randomised_trials
from sim.models import BotParams


def test_hinge_box_opens_and_closes():
    opened, closed = hinge_box_cycle()
    assert opened.success and closed.success
    assert opened.final_angle == pytest.approx(math.pi / 2, abs=math.radians(2))
    assert closed.final_angle == pytest.approx(0.0, abs=math.radians(2))


def test_nominal_bot_folds_180():
    r = fold(BotParams())
    assert r.success
    assert r.final_angle == pytest.approx(math.pi, abs=math.radians(2))


def test_sim_torque_matches_hand_calculation():
    p = BotParams()
    # Sim should need roughly m*g*r; allow 25% for damping and dynamics.
    assert min_fold_torque(p) == pytest.approx(p.static_fold_torque, rel=0.25)


def test_too_weak_servo_fails():
    p = BotParams()
    assert not fold(BotParams(stall_torque=0.5 * p.static_fold_torque)).success


def test_randomised_folds_all_succeed():
    results = randomised_trials(20)
    assert all(r.success for _, r in results)
