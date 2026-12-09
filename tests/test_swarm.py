import random

import numpy as np
import pytest

from swarm.gym_env import HexagonEnv
from swarm.lattice import corners, distance, hexagon, neighbours
from swarm.planner import line_start, plan, run_scripted, scattered_start
from swarm.skills import fold_over
from swarm.world import GridWorld, find_hexagon, fold_move, hexagon_possible


def test_lattice_hexagon_is_a_ring_around_its_vertex():
    v = (2, -1)
    h = hexagon(v)
    assert all(v in corners(c) for c in h)
    assert all(h[(k + 1) % 6] in neighbours(h[k]) for k in range(6))


def test_lattice_neighbours_are_symmetric_and_one_apart():
    for c in [(0, 0, 0), (3, -2, 1)]:
        for n in neighbours(c):
            assert c in neighbours(n) and distance(c, n) == 1


def test_climb_then_descend():
    occ = frozenset({((0, 0, 0), 0), ((0, 0, 1), 0)})
    up = fold_move(occ, ((0, 0, 0), 0), 1)
    assert up.kind == "climb" and up.target == ((0, 0, 1), 1)
    occ2 = frozenset({((0, 0, 1), 0), up.target})
    down = fold_move(occ2, up.target, 1)
    assert down.kind == "descend" and down.target == ((1, 0, 0), 0)


def test_bot_under_another_cannot_move():
    occ = frozenset({((0, 0, 1), 0), ((0, 0, 1), 1), ((0, 0, 0), 0)})
    assert isinstance(fold_move(occ, ((0, 0, 1), 0), 0), str)


def test_world_needs_latch_on_the_fold_edge_only():
    w = GridWorld([((0, 0, 0), 0), ((0, 0, 1), 0)])
    assert not w.send(0, {"cmd": "fold", "edge": 1})["ok"]
    assert w.send(0, {"cmd": "latch", "edge": 1})["ok"]
    assert w.send(0, {"cmd": "fold", "edge": 1})["ok"]
    assert w.positions[0] == ((0, 0, 1), 1)


def test_skill_reports_illegal_moves_without_touching_world():
    w = GridWorld([((0, 0, 0), 0), ((0, 0, 1), 0)])
    r = fold_over(w, 0, 0)
    assert not r.ok and w.steps == 0


def test_parity_rules_out_lopsided_starts():
    lopsided = frozenset({((0, 0, 0), 0), ((0, 0, 1), 0), ((1, 0, 0), 0),
                          ((0, 1, 0), 0), ((1, -1, 0), 0), ((0, -1, 1), 0)})
    assert not hexagon_possible(lopsided)
    assert plan(lopsided) is None


@pytest.mark.parametrize("fail_rate", [0.0, 0.2])
def test_p3_gate_scripted_planner_forms_hexagon(fail_rate):
    rng = random.Random(42)
    for k in range(30):
        w = GridWorld(scattered_start(rng=rng), fail_rate=fail_rate, seed=k)
        e = run_scripted(w)
        assert e.solved and find_hexagon(w.occupancy())


def test_line_start_forms_hexagon():
    assert run_scripted(GridWorld(line_start())).solved


def test_gym_env_reaches_hexagon_following_the_plan():
    env = HexagonEnv()
    obs, info = env.reset(seed=1)
    assert env.observation_space.contains(obs)
    p = plan(env.world.occupancy())
    done = False
    for pos, edge in p.moves:
        bot = env.world.positions.index(pos)
        assert info["action_mask"][bot * 3 + edge] == 1
        obs, reward, done, trunc, info = env.step(bot * 3 + edge)
    assert done and reward > 0
