"""Gymnasium environment over the grid sim, so RL libraries can plug in.

Action: ``bot * 3 + edge`` (18 actions for six bots), run as ``fold_over``.
Observation: each bot's (i, j, o, level), shifted so the bots' bounding box starts at 0.
Reward: -1 per action, -1 more if the executor rejected it, +50 on forming a hexagon.
``info["action_mask"]`` marks the actions the executor would accept.
"""

from __future__ import annotations

import random

import gymnasium as gym
import numpy as np
from gymnasium import spaces

from swarm.planner import scattered_start
from swarm.skills import fold_over, legal_folds
from swarm.world import GridWorld

N_BOTS = 6
SPAN = 32  # observation coordinates are clipped to 0 .. SPAN-1


class HexagonEnv(gym.Env):
    metadata = {"render_modes": ["ansi"]}

    def __init__(self, max_steps: int = 60, fail_rate: float = 0.0, render_mode: str | None = None):
        self.max_steps = max_steps
        self.fail_rate = fail_rate
        self.render_mode = render_mode
        self.action_space = spaces.Discrete(N_BOTS * 3)
        self.observation_space = spaces.Box(0, SPAN - 1, shape=(N_BOTS, 4), dtype=np.int64)
        self.world: GridWorld | None = None
        self.t = 0

    def _obs(self) -> np.ndarray:
        pos = np.array([[c[0], c[1], c[2], z] for c, z in self.world.positions], dtype=np.int64)
        pos[:, :2] -= pos[:, :2].min(axis=0)
        return np.clip(pos, 0, SPAN - 1)

    def _info(self) -> dict:
        mask = np.zeros(N_BOTS * 3, dtype=np.int8)
        for bot, edge, _ in legal_folds(self.world.get_state()):
            mask[bot * 3 + edge] = 1
        return {"action_mask": mask, "hexagon": self.world.get_state()["hexagon"]}

    def reset(self, *, seed: int | None = None, options: dict | None = None):
        super().reset(seed=seed)
        rng = random.Random(int(self.np_random.integers(2**31)))
        start = (options or {}).get("start") or scattered_start(N_BOTS, rng)
        self.world = GridWorld(list(start), fail_rate=self.fail_rate, seed=rng.randrange(2**31))
        self.t = 0
        return self._obs(), self._info()

    def step(self, action):
        bot, edge = divmod(int(action), 3)
        result = fold_over(self.world, bot, edge)
        self.t += 1
        info = self._info()
        done = info["hexagon"] is not None
        reward = -1.0 - (0.0 if result.ok or result.retryable else 1.0) + (50.0 if done else 0.0)
        info["skill_error"] = result.error
        return self._obs(), reward, done, self.t >= self.max_steps and not done, info

    def render(self):
        if self.render_mode == "ansi":
            return "\n".join(f"bot {b}: cell {c} level {z}" for b, (c, z) in enumerate(self.world.positions))
        return None
