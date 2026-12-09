# npc: microbot swarm

A swarm of six triangular microbots that climb over each other, driven by an LLM brain.
Everything is proven in simulation before any hardware is bought.

## Status

| Phase | What | State |
| --- | --- | --- |
| P0 | Learn the tools: a hinged box in MuJoCo and Webots | MuJoCo done, Webots to do |
| P1 | One bot: triangle, hinge, 3 connectors, 60 g | Fold torque checked in MuJoCo against the MG90S |
| P2 | Two-bot fold: latch, fold 180°, release | Fold only (no latch/release yet) |
| P3+ | Grid sim, LLM brain, evals, autoresearch, firmware, hardware | Not started |

## First results (MuJoCo, nominal bot: 8 cm side, 15 mm thick, 60 g)

- Torque to fold one bot over its neighbour: 13.6 mN·m by hand (m·g·r), 14.5 mN·m in sim.
- MG90S stall torque is 176.5 mN·m, about **12x** what the fold needs.
- Fold takes about 0.3 s; 20 of 20 folds succeed with mass and friction randomised ±20%.

These numbers assume the hinge torque reaches the joint directly. Gearing, the latch
and the real hinge geometry still need modelling (P2).

## Run it

```bash
pip install -r requirements.txt
python -m sim.fold_check --trials 20
python -m pytest -q
```

## Layout

- `sim/models.py`: MJCF builders for the hinge box and the two-bot fold, from `BotParams`
- `sim/fold_check.py`: runs the folds, randomised trials and the minimum-torque search
- `tests/`: checks for the above
