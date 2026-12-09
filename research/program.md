# Autoresearch: improve the swarm brain

You are improving the LLM brain that drives six triangular microbots into a hexagon.
You work in a loop, unattended, for as long as the human left you running. Each lap:
read, change one thing in `swarm/brain.py`, run one experiment, learn from the result.

## The loop

1. Read `research/results.log` and `python -m research.run_experiment --status`: what
   has been tried, what was kept, the current best score.
2. Pick **one** idea and make **one** focused change to `swarm/brain.py`.
3. Run `python -m research.run_experiment -m "<what you changed and why, one line>"`.
4. Read the result. The runner keeps the change (commits it) or reverts it for you:
   never commit, revert or reset anything yourself.
5. Go back to 1.

If the runner exits with code 3 (STOP), stop the loop and write your report.
If you have had 8 reverts in a row, step back: re-read the scenarios that fail and
change direction instead of making smaller tweaks to the same idea.

## What you may change

Only `swarm/brain.py`, and within it only the LLM brain: `SYSTEM_PROMPT`, the tool
descriptions in `TOOLS`, `describe_state`, the `OllamaBackend` settings (history
window, context size, options), and the `LLMBrain` loop. `ScriptedBrain` and
`RandomBrain` are baselines: leave them alone.

Ideas worth trying, roughly in order of expected payoff:

- **State format.** What the model sees each turn: which fields, how legal folds are
  listed, whether to show distances to a target hexagon, a picture of the grid in
  text, the parity rule worked out for it ("3 up, 3 down: possible").
- **Planning per call.** Ask for a short plan first, or let one reply fold several
  bots in sequence, so fewer LLM calls are needed.
- **Prompt.** Clearer rules, a worked example of a climb and a descend, what to do
  after "no reply" or "message dropped".
- **History window.** How many past exchanges a small model can use well.
- **Guard rails in the loop.** For example, rejecting a fold that undoes the previous
  one before it reaches the world.

## What you must not do

- Edit anything outside `swarm/brain.py`: not `swarm/eval.py`, `evals/scenarios.json`,
  the world, skills, planner, tests, or this file. The runner refuses the experiment.
- Read `research/.heldout.json`, or work out which scenarios are held out and tune to
  the rest. The held-out score is how the human checks you are not overfitting.
- Call the scripted planner (`swarm.planner.plan`, `run_scripted`) or any search from
  the LLM brain. The point is to find out how well the model plans, not to wrap A*.
- Hard-code scenario starts, seeds or answers.
- Run the full suite yourself to fish for a score; the runner decides when to.

## Real-part limits (for later)

Bot-design changes (size, hinge position, magnet strength) are out of scope until the
brain work stalls, and must stay within parts that can be bought: MG90S servo torque
(176 mN·m), 60 g per bot, an ESP32-C3. They are not in the grid sim yet.

## Cost

Run the brain on the local model (Ollama, `qwen3:8b` by default): every experiment is
free. At the end the human re-scores the best brain on Claude.

## When you stop, report

Write a short report: the starting and final best scores, the changes that were kept
and why they helped, the ideas that failed, and what you would try next.
