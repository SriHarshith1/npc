"""Skills + executor: the layer between the brain and the World.

The brain picks a skill; the executor checks it is legal, runs it as world
commands, and reports back what happened. The brain never sends raw commands.
"""

from __future__ import annotations

from dataclasses import dataclass

from swarm.world import Fold, GridWorld, World, fold_move


@dataclass
class SkillResult:
    ok: bool
    error: str | None = None
    retryable: bool = False  # True when the same skill may work if tried again


def _positions(state: dict) -> list:
    return [(tuple(b["cell"]), b["level"]) for b in state["bots"]]


def check_fold_over(state: dict, bot: int, edge: int) -> Fold | str:
    """Is ``fold_over(bot, edge)`` legal in this state? Returns the move or the reason not."""
    pos = _positions(state)
    if not 0 <= bot < len(pos):
        return f"no bot {bot}"
    if edge not in (0, 1, 2):
        return "edge must be 0, 1 or 2"
    return fold_move(frozenset(pos), pos[bot], edge)


def fold_over(world: World, bot: int, edge: int) -> SkillResult:
    """Release every other latch, latch ``edge``, fold, release."""
    state = world.get_state()
    move = check_fold_over(state, bot, edge)
    if isinstance(move, str):
        return SkillResult(False, move)
    for other in state["bots"][bot]["latched"]:
        if other != edge:
            r = world.send(bot, {"cmd": "release", "edge": other})
            if not r["ok"]:
                return SkillResult(False, r["error"], retryable=True)
    r = world.send(bot, {"cmd": "latch", "edge": edge})
    if not r["ok"]:
        return SkillResult(False, r["error"], retryable=True)
    r = world.send(bot, {"cmd": "fold", "edge": edge})
    # A dropped release leaves the edge latched; the next fold_over releases it first.
    world.send(bot, {"cmd": "release", "edge": edge})
    if not r["ok"]:
        return SkillResult(False, r["error"], retryable=True)
    return SkillResult(True)


def legal_folds(state: dict) -> list[tuple[int, int, Fold]]:
    """Every (bot, edge, move) the executor would accept right now."""
    out = []
    for bot in range(len(state["bots"])):
        for edge in range(3):
            m = check_fold_over(state, bot, edge)
            if not isinstance(m, str):
                out.append((bot, edge, m))
    return out


__all__ = ["GridWorld", "SkillResult", "check_fold_over", "fold_over", "legal_folds"]
