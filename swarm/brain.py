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


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict


@dataclass
class Turn:
    """One model reply, in a backend-neutral shape."""

    calls: list[ToolCall]
    refused: bool = False
    input_tokens: int = 0
    output_tokens: int = 0


class AnthropicBackend:
    """Claude through the Messages API."""

    def __init__(self, client=None, model: str = MODEL, effort: str = "medium"):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client, self.model, self.effort = client, model, effort
        self.messages: list = []

    def start(self, text: str) -> None:
        self.messages = [{"role": "user", "content": text}]

    def step(self) -> Turn:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=self.messages,
            output_config={"effort": self.effort},
            # If a safety classifier declines a turn, the API reruns it on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        self.messages.append({"role": "assistant", "content": response.content})
        calls = [ToolCall(b.id, b.name, dict(b.input)) for b in response.content if b.type == "tool_use"]
        return Turn(calls, response.stop_reason == "refusal",
                    response.usage.input_tokens, response.usage.output_tokens)

    def results(self, results: list[tuple[ToolCall, str, bool]]) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": text, "is_error": err} for c, text, err in results
        ]})

    def nudge(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})


LOCAL_MODEL = "qwen3:8b"  # fits a 16 GB Mac; qwen4 (35B-A3B, ~37 GB) needs 48 GB or more


class OllamaBackend:
    """A local model served by Ollama (https://ollama.com), through its /api/chat endpoint.

    Small models lose track in long histories, so only the first message and the last
    ``memory_turns`` exchanges are sent; every tool result carries the full state anyway.
    """

    def __init__(self, model: str = LOCAL_MODEL, url: str = "http://localhost:11434",
                 memory_turns: int = 4, seed: int = 0, timeout: float = 300.0):
        self.model, self.url, self.memory_turns, self.seed, self.timeout = model, url.rstrip("/"), memory_turns, seed, timeout
        self.messages: list = []
        self.n = 0

    def start(self, text: str) -> None:
        self.messages = [{"role": "user", "content": text}]

    def _window(self) -> list:
        # Cut only at an assistant message, so every tool result keeps the call it answers.
        starts = [i for i, m in enumerate(self.messages) if m["role"] == "assistant"]
        keep = starts[-self.memory_turns:] if self.memory_turns else []
        tail = self.messages[keep[0]:] if keep else self.messages[1:]
        return [{"role": "system", "content": SYSTEM_PROMPT}, self.messages[0], *tail]

    def step(self) -> Turn:
        import urllib.request

        body = {
            "model": self.model,
            "messages": self._window(),
            "tools": [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                        "parameters": t["input_schema"]}} for t in TOOLS],
            "stream": False,
            "options": {"temperature": 0, "seed": self.seed, "num_ctx": 16384},
        }
        req = urllib.request.Request(self.url + "/api/chat", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            data = json.loads(r.read())
        msg = data.get("message", {})
        self.messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            args = fn.get("arguments", {})
            if isinstance(args, str):  # some models return arguments as a JSON string
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            self.n += 1
            calls.append(ToolCall(f"call{self.n}", fn.get("name", ""), args if isinstance(args, dict) else {}))
        return Turn(calls, False, data.get("prompt_eval_count", 0), data.get("eval_count", 0))

    def results(self, results: list[tuple[ToolCall, str, bool]]) -> None:
        for c, text, err in results:
            self.messages.append({"role": "tool", "tool_name": c.name, "content": ("ERROR: " if err else "") + text})

    def nudge(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})


def _as_int(v):
    """Accept 3, 3.0 and "3" from models that are loose with types; None otherwise."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else None


class LLMBrain:
    """A model picks each fold through tool calls. The loop is the same for every backend."""

    name = "llm"

    def __init__(self, client=None, model: str = MODEL, effort: str = "medium", max_llm_calls: int = 40,
                 backend=None):
        self.backend = backend or AnthropicBackend(client, model, effort)
        self.max_llm_calls = max_llm_calls

    def run(self, world: GridWorld, max_skills: int = 60) -> BrainResult:
        result = BrainResult()
        skills = 0
        self.backend.start("Current state:\n" + describe_state(world))
        while result.llm_calls < self.max_llm_calls and skills < max_skills:
            turn = self.backend.step()
            result.llm_calls += 1
            result.input_tokens += turn.input_tokens
            result.output_tokens += turn.output_tokens
            if turn.refused:
                result.reason = "model refused"
                break
            if not turn.calls:
                if world.get_state()["hexagon"]:
                    break
                self.backend.nudge("The hexagon is not formed yet. Call fold_over, or give_up if it is impossible.\n"
                                   "State:\n" + describe_state(world))
                continue
            out = []
            for call in turn.calls:
                if call.name == "give_up":
                    result.gave_up = True
                    result.reason = str(call.input.get("reason", ""))
                    out.append((call, "Noted.", False))
                    continue
                if call.name != "fold_over":
                    out.append((call, f"Unknown tool {call.name!r}. Use fold_over or give_up.", True))
                    continue
                bot, edge = _as_int(call.input.get("bot")), _as_int(call.input.get("edge"))
                if bot is None or edge is None:
                    out.append((call, "bot and edge must be integers", True))
                    continue
                skills += 1
                r = fold_over(world, bot, edge)
                out.append((call, ("ok" if r.ok else f"failed: {r.error}") + "\nState:\n" + describe_state(world),
                            not r.ok))
            self.backend.results(out)
            if result.gave_up or world.get_state()["hexagon"]:
                break
        return result


class LocalBrain(LLMBrain):
    """The LLM brain on a local Ollama model: free to run, so autoresearch uses it."""

    name = "local"

    def __init__(self, model: str = LOCAL_MODEL, url: str = "http://localhost:11434", max_llm_calls: int = 40, **kw):
        super().__init__(backend=OllamaBackend(model, url, **kw), max_llm_calls=max_llm_calls)
