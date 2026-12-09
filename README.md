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
| P4 | LLM brain + evals | Eval locked, baselines scored; LLM brain runs on a local Ollama model or Claude, tested against fakes, **not yet scored** |
| P5 | Autoresearch | Loop built and tested end to end against a fake model; ready to run overnight on your Mac |
| P6+ | Firmware, hardware | Not started |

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

## P4: eval suite and brains

`evals/scenarios.json` holds 36 fixed scenarios, pinned by a SHA-256 in `swarm/eval.py`;
the eval refuses to score a suite that changed. 7 are held out, 10 form the quick suite.

| Group | Scenarios | What it tests |
| --- | --- | --- |
| form | 12 scattered starts + a line | Planning a fold sequence to a hexagon |
| recover | 6 with 20% fold slips, 6 with one bot that never answers | Replanning after failure |
| noisy | 6 with 15% of radio commands lost | Coping with an unreliable link |
| limits | 5 lopsided (not 3 up + 3 down) starts | Giving up instead of looping |

Score out of 100: 60 × success + 15 × efficiency (fewest possible folds ÷ folds used)
+ 10 × (1 − invalid action rate) + 15 × recovery. LLM calls and tokens are reported
beside it.

| Brain | Visible score | Held-out score | Notes |
| --- | --- | --- | --- |
| Scripted planner (weighted A*) | 99.8 | 99.3 | 36/36 scenarios |
| Random legal folds | 16.9 | 23.5 | 2/36 scenarios |
| Local LLM (`qwen3:8b` via Ollama) | not run | not run | run on your Mac (below) |
| Claude (`claude-opus-5-5`) | not run | not run | needs an API key; for re-scoring the best brain |

The LLM brain (`swarm/brain.py`) reads the state as JSON (bots, each bot's fixed floor
pointing, every legal fold and where it lands) and acts through two tools, `fold_over`
and `give_up`, in a loop capped at 40 LLM calls and 60 folds. It enables the API's
server-side refusal fallback (`fallbacks: "default"`), so a declined turn is rerun on a
fallback model instead of stopping the episode.

**The P5 gate needs rethinking.** The scripted planner is within 1 point of the maximum
score, so "the LLM brain beats the scripted planner" can't happen on this suite. Options:
scenarios the planner handles badly (more bots, bots whose position is only roughly
known), or a gate of "matches the planner while costing less than X per episode".

### Running the brain on a local model

The brain loop is shared; a backend talks to the model. `OllamaBackend` uses Ollama's
`/api/chat` with temperature 0 and a fixed seed, and sends only the first state and
the last 4 exchanges, since small models lose track in long histories (each tool
result already carries the full state).

On a 16 GB Mac, use `qwen3:8b` (about 5 GB). Qwen 4 so far comes only as 35B-A3B,
about 37 GB at 4-bit, which needs a 48 GB+ machine; switch with `--model` when a
smaller one is out.

```bash
brew install ollama        # or the app from ollama.com
ollama serve &             # skip if the app is running
ollama pull qwen3:8b
python -m swarm.eval --brain local --quick -v    # 10 scenarios
python -m swarm.eval --brain local               # all 36
```

## P5: autoresearch loop

A coding agent improves `swarm/brain.py` overnight on the local model, following the
rules in `research/program.md`. After each edit it runs one experiment:

```bash
python -m research.run_experiment -m "what changed and why"
```

The runner refuses unless `swarm/brain.py` is the only changed file. It screens on the
7 visible quick scenarios and reverts if the score is no better. Otherwise it confirms
on all 36 and keeps the change (one commit) only if the visible score rises. If the
hidden held-out score falls more than 2 points while the visible one rises, it reverts
and tells the agent to stop: the overfitting signal. Every experiment gets a line in
`research/results.log`; held-out scores stay in `research/.heldout.json` (not committed).

To run it overnight (Ollama running, `qwen3:8b` pulled):

```bash
git checkout -b autoresearch/$(date +%Y%m%d)
python -m research.run_experiment --baseline
claude "Read research/program.md and run the loop until I stop you."
```

In the morning: `python -m research.run_experiment --status`, read the agent's report,
and check `research/.heldout.json` yourself.

## Run it

```bash
pip install -r requirements.txt
python -m sim.fold_check --trials 20
python -m sim.p2_sequence --ramp 1.0 -v
python -m swarm.p3_gate
python -m swarm.eval                       # scripted + random brains
ANTHROPIC_API_KEY=... python -m swarm.eval --brain llm --quick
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
- `swarm/brain.py`: scripted, random and LLM brains (the file autoresearch will edit)
- `swarm/eval.py`, `evals/scenarios.json`: the locked eval
- `research/program.md`, `research/run_experiment.py`: the autoresearch rules and runner
- `tests/`: checks for the above
