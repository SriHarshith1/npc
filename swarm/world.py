"""The World interface and the grid-sim backend.

The brain only ever sees ``World``: ``get_state()`` and ``send(bot, command)``.
``GridWorld`` implements it on the triangular lattice. Later the physics sims and the
real bots implement the same two methods.

Movement rule (from the physics sim): a bot folds 180° about one of its edges.

* **climb**: about its top edge, over a same-level neighbour across that edge. The bot
  lands on top of that neighbour (one level up). The neighbour is the pivot.
* **descend**: about its bottom edge, while resting on another bot. The bot lands in
  the cell across that edge, one level down, beside the bot it rested on (the pivot).

A bot can only move if nothing is on top of it, and it must be latched to its pivot
on that edge and to nothing else. The swarm does not have to stay in one piece: the
bots lie on the floor and talk over radio, so a split costs nothing, and requiring
it made a hexagon reachable from only 3 of 30 random starts (30 of 30 without it).

Parity: every fold moves a bot one cell, changes its level by one, and flips its
triangle between pointing up and down, so (pointing + level) mod 2 never changes.
A hexagon needs three bots of each pointing on the floor; ``hexagon_possible`` checks
that before any search.

Commands: ``{"cmd": "latch" | "release" | "fold", "edge": 0 | 1 | 2}``.
"""

from __future__ import annotations

import abc
import random
from collections import deque
from dataclasses import dataclass, field

from swarm.lattice import Cell, corners, hexagon, neighbours

Pos = tuple[Cell, int]  # (cell, level); level 0 is the floor


class World(abc.ABC):
    @abc.abstractmethod
    def get_state(self) -> dict: ...

    @abc.abstractmethod
    def send(self, bot: int, command: dict) -> dict:
        """Run one command; returns ``{"ok": bool, "error": str | None}``."""


# ---------------------------------------------------------------- rules on positions


def connected(occ: set[Pos] | frozenset[Pos]) -> bool:
    if len(occ) <= 1:
        return True
    start = next(iter(occ))
    seen = {start}
    todo = deque([start])
    while todo:
        c, z = todo.popleft()
        for nb in [(n, z) for n in neighbours(c)] + [(c, z - 1), (c, z + 1)]:
            if nb in occ and nb not in seen:
                seen.add(nb)
                todo.append(nb)
    return len(seen) == len(occ)


@dataclass(frozen=True)
class Fold:
    kind: str  # "climb" or "descend"
    target: Pos
    pivot: Pos


def fold_move(occ: frozenset[Pos], pos: Pos, edge: int) -> Fold | str:
    """Where a fold of the bot at ``pos`` about ``edge`` lands, or why it can't happen.

    Ignores latches: this is the geometry and connectivity check only.
    """
    cell, z = pos
    if (cell, z + 1) in occ:
        return "another bot is on top of it"
    n = neighbours(cell)[edge]
    if (n, z) in occ:
        if (n, z + 1) in occ:
            return "the bot across that edge already has a bot on top"
        move = Fold("climb", (n, z + 1), (n, z))
    elif z == 0:
        return "nothing across that edge to fold over"
    elif (n, z - 1) in occ:
        return "landing spot is taken"
    elif z - 1 > 0 and (n, z - 2) not in occ:
        return "nothing under the landing spot to rest on"
    else:
        move = Fold("descend", (n, z - 1), (cell, z - 1))
    return move


def floor_pointing(pos: Pos) -> int:
    """Which way the bot points (0 up, 1 down) whenever it is on the floor; never changes."""
    (_, _, o), z = pos
    return (o + z) % 2


def hexagon_possible(occ: frozenset[Pos] | set[Pos]) -> bool:
    """A hexagon needs 3 up and 3 down on the floor; the fold parity fixes each bot's."""
    return len(occ) == 6 and sum(floor_pointing(p) for p in occ) == 3


def find_hexagon(occ: frozenset[Pos] | set[Pos]) -> tuple[int, int] | None:
    """The vertex of the hexagon the bots form on the floor, or None."""
    if len(occ) != 6 or any(z != 0 for _, z in occ):
        return None
    cells = {c for c, _ in occ}
    for v in corners(next(iter(cells))):
        if set(hexagon(v)) == cells:
            return v
    return None


# ---------------------------------------------------------------- grid-sim backend


@dataclass
class GridWorld(World):
    positions: list[Pos]
    fail_rate: float = 0.0  # chance a fold slips and the bot stays put
    drop_rate: float = 0.0  # chance a radio command is lost (nothing happens)
    dead: set[int] = field(default_factory=set)  # bots that never answer
    seed: int | None = None
    latched: list[set[int]] = field(init=False)
    steps: int = field(default=0, init=False)
    folds: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        self.latched = [set() for _ in self.positions]
        self.rng = random.Random(self.seed)

    def occupancy(self) -> frozenset[Pos]:
        return frozenset(self.positions)

    def get_state(self) -> dict:
        return {
            "step": self.steps,
            "bots": [
                {"id": b, "cell": list(c), "level": z, "latched": sorted(self.latched[b])}
                for b, (c, z) in enumerate(self.positions)
            ],
            "hexagon": find_hexagon(self.occupancy()),
        }

    def _pivot(self, bot: int, edge: int) -> Pos | None:
        """The bot this one's ``edge`` touches: across it on the same level, else underneath."""
        cell, z = self.positions[bot]
        n = (neighbours(cell)[edge], z)
        if n in self.positions:
            return n
        if z > 0:
            return (cell, z - 1)
        return None

    def send(self, bot: int, command: dict) -> dict:
        self.steps += 1
        if not 0 <= bot < len(self.positions):
            return {"ok": False, "error": f"no bot {bot}"}
        if bot in self.dead:
            return {"ok": False, "error": "no reply"}
        if self.rng.random() < self.drop_rate:
            return {"ok": False, "error": "message dropped"}
        cmd, edge = command.get("cmd"), command.get("edge")
        if edge not in (0, 1, 2):
            return {"ok": False, "error": "edge must be 0, 1 or 2"}

        if cmd == "latch":
            if self._pivot(bot, edge) is None:
                return {"ok": False, "error": "nothing to latch to on that edge"}
            self.latched[bot].add(edge)
            return {"ok": True, "error": None}
        if cmd == "release":
            self.latched[bot].discard(edge)
            return {"ok": True, "error": None}
        if cmd != "fold":
            return {"ok": False, "error": f"unknown command {cmd!r}"}

        if self.latched[bot] != {edge}:
            return {"ok": False, "error": f"must be latched on edge {edge} only (latched: {sorted(self.latched[bot])})"}
        move = fold_move(self.occupancy(), self.positions[bot], edge)
        if isinstance(move, str):
            return {"ok": False, "error": move}
        self.folds += 1
        if self.rng.random() < self.fail_rate:
            return {"ok": False, "error": "fold failed: latch slipped, bot did not move"}
        self.positions[bot] = move.target
        return {"ok": True, "error": None}
