# npc: microbot swarm

A swarm of six triangular microbots that climb over each other, driven by an LLM brain.
Everything is proven in simulation before any hardware is bought.

## Status

| Phase | What | State |
| --- | --- | --- |
| P0 | Learn the tools: a hinged box in MuJoCo and Webots | MuJoCo done, Webots to do |
| P1 | One bot: triangle, hinge, 3 connectors, 60 g | Fold torque checked in MuJoCo against the MG90S |
| P2 | Two-bot fold: latch, fold 180°, release | **Gate passed in MuJoCo**: 20/20 (and 50/50) randomised runs |
| P3 | Grid sim + Gymnasium, scripted six-bot planner | **Gate passed**: 500/500 scattered starts → hexagon |
| P4+ | LLM brain, evals, autoresearch, firmware, hardware | Not started |

## First results (MuJoCo, nominal bot: 8 cm side, 15 mm thick, 60 g)

- Torque to fold one bot over its neighbour: 13.6 mN·m by hand (m·g·r), 14.5 mN·m in sim.
- MG90S stall torque is 176.5 mN·m, about **12x** what the fold needs.
- Fold takes about 0.3 s; 20 of 20 folds succeed with mass and friction randomised ±20%.

These numbers assume the hinge torque reaches the joint directly. Gearing and the real
hinge geometry are not modelled yet.

## P2: latch, fold, release

Bot B's edge connector (8 g of its 60 g) latches onto bot A, the servo folds B's body
180° over A, then the latch lets go. A is held by the rest of the swarm. Each run
randomises mass and friction by ±20% and starts B up to 2 mm and 3° out of line.

- **20 of 20 runs pass** every step: latched within 0.5 mm, folded within 5°, B stays
  on A after release, and a lift of 1.5× B's weight frees B only once released.
- **The latch is now the weak point, not the servo.** During the fold the latch must
  hold a moment of:

  | Fold command | Peak latch moment | Peak latch force |
  | --- | --- | --- |
  | Step | 129 mN·m | 5.6 N |
  | Ramped over 0.3 s | 119 mN·m | 2.3 N |
  | Ramped over 0.6 s | 75 mN·m | 1.5 N |
  | Ramped over 1.0 s | 53 mN·m | 1.1 N |

  A magnet resists that moment roughly as hold force × lever. With about 7.5 mm of lever
  (half the bot's thickness), a step command needs about 17 N of hold; a 1 s ramp needs
  about 7 N. So the firmware should ramp the fold, and the P7 latch bench test should
  measure the moment the magnet holds, not just its pull.

**Sim assumptions to check on the bench:** the latch is a weld stiffened to act like a
magnet that pulls several newtons near its seat (the default weld pulled only ~0.4 N,
less than floor friction, and failed to seat). The 17.8 N it shows while engaging is
that stiff weld snapping across 2 mm, and says little about a real magnet.

## P3: grid sim and scripted planner

![Scripted planner turning a scattered start into a hexagon in 8 folds](docs/p3_example.svg)

The grid sim models what the physics sim showed a bot can do: fold 180° about one of
its edges. About its top edge it **climbs** onto the neighbour across that edge; about
its bottom edge, while resting on another bot, it **descends** into the cell beside it.

| Scenario | Result (100 random starts) |
| --- | --- |
| Scattered start → hexagon | 100/100, 6.0 folds on average, at most 10 |
| Same, 10% of folds slip | 100/100, 6.6 folds on average |
| Same, one bot stops answering | 100/100, 7.9 folds on average |
| Line → hexagon | Solved in 10 folds |
| 4 up + 2 down triangles | Correctly refused as impossible |
| Random agent with legal moves only | 0/200 within 60 actions |

Two findings that change the design and the eval suite:

- **Parity: a hexagon needs a balanced start.** Every fold flips a bot between pointing
  up and pointing down while moving it one level, so each bot's pointing on the floor
  never changes. A hexagon needs 3 up and 3 down. Six bots placed 4–2 or 5–1 can never
  form one, so place them balanced, and the "Limits" eval scenarios get a free case.
- **The swarm must be allowed to split.** Requiring every bot to stay connected made a
  hexagon reachable from only 3 of 30 balanced starts (30 of 30 without it). Bots on
  the floor don't need each other to stay up and talk by radio, so the grid sim only
  requires a pivot for each fold.

Layers, as in the plan's architecture: `World` (`get_state()`, `send(bot, command)`)
→ `GridWorld` backend with latch/fold/release commands → `fold_over` skill and
executor → scripted planner (weighted A* with a bot-to-cell matching heuristic,
replanning after failed folds). `HexagonEnv` wraps the same thing for Gymnasium, with
an action mask.

## Run it

```bash
pip install -r requirements.txt
python -m sim.fold_check --trials 20
python -m sim.p2_sequence --ramp 1.0 -v
python -m swarm.p3_gate
python -m swarm.render --out docs/p3_example.svg
python -m pytest -q
```

## Layout

- `sim/models.py`: MJCF builders for the hinge box and the two-bot fold, from `BotParams`
- `sim/fold_check.py`: runs the folds, randomised trials and the minimum-torque search
- `sim/p2_sequence.py`: the P2 gate: latch, fold, release, with randomised runs
- `swarm/lattice.py`: triangular lattice geometry
- `swarm/world.py`: the `World` interface, fold rules, parity check, `GridWorld`
- `swarm/skills.py`: `fold_over` skill and executor
- `swarm/planner.py`: scripted planner, scattered and line starts
- `swarm/gym_env.py`: Gymnasium `HexagonEnv`
- `swarm/p3_gate.py`, `swarm/render.py`: the P3 gate and the filmstrip above
- `tests/`: checks for the above
