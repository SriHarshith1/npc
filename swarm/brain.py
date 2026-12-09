"""Brains: things that drive a World to a hexagon through the skills layer.

Every brain has ``run(world) -> BrainResult`` and touches the world only through
``fold_over``. Three so far:

* ``ScriptedBrain``: the A* planner (the baseline).
* ``RandomBrain``: picks a random legal fold (the floor).
* ``LLMBrain``: Claude chooses each fold through tool calls (the thing autoresearch tunes).

This file is what the autoresearch agent edits: the prompt, the state format, the
tool descriptions and the loop. ``eval.py`` and the scenario suite are off limits.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass

from swarm.planner import run_scripted
from swarm.skills import fold_over, legal_folds
from swarm.world import GridWorld


@dataclass
class BrainResult:
    gave_up: bool = False  # the brain declared the goal impossible
    reason: str = ""
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class ScriptedBrain:
    name = "scripted"

    def run(self, world: GridWorld, max_skills: int = 60) -> BrainResult:
        e = run_scripted(world, max_skills=max_skills)
        return BrainResult(gave_up=e.gave_up, reason="planner found no route" if e.gave_up else "")


class RandomBrain:
    name = "random"

    def __init__(self, seed: int = 0):
        self.rng = random.Random(seed)

    def run(self, world: GridWorld, max_skills: int = 60) -> BrainResult:
        for _ in range(max_skills):
            state = world.get_state()
            if state["hexagon"]:
                break
            moves = legal_folds(state)
            if not moves:
                break
            bot, edge, _ = self.rng.choice(moves)
            fold_over(world, bot, edge)
        return BrainResult()


# ---------------------------------------------------------------- LLM brain

MODEL = "claude-opus-5-5"

SYSTEM_PROMPT = """\
You control a swarm of six triangular robots on a triangular grid. Goal: get all six
onto the floor (level 0) as a hexagon, the six triangles around one shared corner.

Grid: each cell is (i, j, o). o = 0 is an up-pointing triangle with corners
(i,j), (i+1,j), (i,j+1); o = 1 is a down-pointing triangle with corners
(i+1,j), (i+1,j+1), (i,j+1). The hexagon around corner (x, y) is the cells
(x,y,0), (x,y-1,1), (x,y-1,0), (x-1,y-1,1), (x-1,y,0), (x-1,y,1).

Each bot moves only by fold_over(bot, edge): it flips 180 degrees about one of its
three edges. It either climbs onto the bot across that edge (one level up) or, if it
is resting on another bot, descends into the empty floor cell across that edge.
A bot with another bot on top cannot move. Every fold flips a bot between pointing
up and down, so a bot's pointing on the floor never changes: a hexagon needs exactly
three bots of each pointing. If that cannot be met, call give_up instead of folding.

Folds can fail (a latch slips, a radio message is lost, or a bot stops answering).
Read each result, and plan around a bot that keeps returning "no reply".
The state lists every legal fold and where it lands. Use as few folds as you can.
"""

TOOLS = [
    {
        "name": "fold_over",
        "description": "Fold one bot 180 degrees about one of its edges. Returns the result and the new state.",
        "input_schema": {
            "type": "object",
            "properties": {
                "bot": {"type": "integer", "description": "Bot id, 0-5."},
                "edge": {"type": "integer", "description": "Edge number, 0-2."},
            },
            "required": ["bot", "edge"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "give_up",
        "description": "Declare the hexagon impossible from this state, with the reason.",
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]


def describe_state(world: GridWorld) -> str:
    """The world state as the LLM sees it: bots, pointing on the floor, legal folds."""
    state = world.get_state()
    bots = [
        {"bot": b["id"], "cell": b["cell"], "level": b["level"], "floor_pointing": "up" if (b["cell"][2] + b["level"]) % 2 == 0 else "down"}
        for b in state["bots"]
    ]
    legal = [
        {"bot": bot, "edge": edge, "kind": m.kind, "lands_in": list(m.target[0]), "lands_level": m.target[1]}
        for bot, edge, m in legal_folds(state)
    ]
    return json.dumps({"bots": bots, "legal_folds": legal, "hexagon_formed": state["hexagon"] is not None})


class LLMBrain:
    name = "llm"

    def __init__(self, client=None, model: str = MODEL, effort: str = "medium", max_llm_calls: int = 40):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.model = model
        self.effort = effort
        self.max_llm_calls = max_llm_calls

    def _create(self, messages: list) -> object:
        return self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
            output_config={"effort": self.effort},
            # If a safety classifier declines a turn, the API reruns it on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

    def run(self, world: GridWorld, max_skills: int = 60) -> BrainResult:
        result = BrainResult()
        skills = 0
        messages = [{"role": "user", "content": "Current state:\n" + describe_state(world)}]
        while result.llm_calls < self.max_llm_calls and skills < max_skills:
            response = self._create(messages)
            result.llm_calls += 1
            result.input_tokens += response.usage.input_tokens
            result.output_tokens += response.usage.output_tokens
            messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "refusal":
                result.reason = "model refused"
                break
            calls = [b for b in response.content if b.type == "tool_use"]
            if not calls:
                if world.get_state()["hexagon"]:
                    break
                messages.append({"role": "user", "content": "The hexagon is not formed yet. Call fold_over or give_up."})
                continue
            tool_results = []
            for call in calls:
                if call.name == "give_up":
                    result.gave_up = True
                    result.reason = str(call.input.get("reason", ""))
                    tool_results.append({"type": "tool_result", "tool_use_id": call.id, "content": "Noted."})
                    continue
                bot, edge = call.input.get("bot"), call.input.get("edge")
                if not isinstance(bot, int) or not isinstance(edge, int):
                    tool_results.append({"type": "tool_result", "tool_use_id": call.id, "is_error": True,
                                         "content": "bot and edge must be integers"})
                    continue
                skills += 1
                r = fold_over(world, bot, edge)
                text = ("ok" if r.ok else f"failed: {r.error}") + "\nState:\n" + describe_state(world)
                tool_results.append({"type": "tool_result", "tool_use_id": call.id, "content": text, "is_error": not r.ok})
            messages.append({"role": "user", "content": tool_results})
            if result.gave_up or world.get_state()["hexagon"]:
                break
        return result
