"""Scripted planner: the baseline the LLM brain has to beat.

Weighted A* over swarm configurations. Bots are interchangeable for the goal, so a
search state is just the set of occupied positions; a step is one fold. The heuristic
matches bots to the six cells of a candidate hexagon (Hungarian assignment) and sums
how many folds each bot needs at least.
"""

from __future__ import annotations

import heapq
import itertools
import random
from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from swarm.lattice import corners, distance, hexagon, neighbours
from swarm.skills import fold_over
from swarm.world import GridWorld, Pos, find_hexagon, floor_pointing, fold_move, hexagon_possible

INF = 10**6


def _hex_cost(occ: frozenset[Pos], fixed: frozenset[Pos]) -> int:
    """Lower bound on folds to reach any hexagon near the bots (INF if none fits)."""
    pos = list(occ)
    best = INF
    for v in {v for c, _ in pos for v in corners(c)}:
        targets = hexagon(v)
        if any(z != 0 or c not in targets for c, z in fixed):
            continue
        cost = np.array([
            [max(distance(c, t), z) if floor_pointing((c, z)) == t[2] else INF for t in targets]
            for c, z in pos
        ])
        for k, p in enumerate(pos):
            if p in fixed:
                cost[k] = [0 if t == p[0] else INF for t in targets]
        rows, cols = linear_sum_assignment(cost)
        best = min(best, int(cost[rows, cols].sum()))
    return best


@dataclass
class Plan:
    moves: list[tuple[Pos, int]]  # (position of the bot to move, edge)
    expanded: int  # search nodes expanded

    @property
    def found(self) -> bool:
        return bool(self.moves) or self.expanded == 0


def plan(
    occ: frozenset[Pos],
    fixed: frozenset[Pos] = frozenset(),
    weight: float = 1.5,
    max_nodes: int = 50_000,
) -> Plan | None:
    """Fold sequence that turns ``occ`` into a hexagon; ``fixed`` bots can't move."""
    if find_hexagon(occ):
        return Plan([], 0)
    if not hexagon_possible(occ):
        return None
    tie = itertools.count()
    h0 = _hex_cost(occ, fixed)
    if h0 >= INF:
        return None
    frontier = [(weight * h0, next(tie), 0, occ)]
    parent: dict[frozenset, tuple[frozenset, tuple[Pos, int]] | None] = {occ: None}
    g_best = {occ: 0}
    expanded = 0
    while frontier and expanded < max_nodes:
        _, _, g, cur = heapq.heappop(frontier)
        if g > g_best[cur]:
            continue
        expanded += 1
        if find_hexagon(cur):
            moves = []
            while parent[cur] is not None:
                cur, mv = parent[cur]
                moves.append(mv)
            return Plan(moves[::-1], expanded)
        for p in cur:
            if p in fixed:
                continue
            for edge in range(3):
                m = fold_move(cur, p, edge)
                if isinstance(m, str):
                    continue
                nxt = (cur - {p}) | {m.target}
                if g + 1 < g_best.get(nxt, INF):
                    h = _hex_cost(nxt, fixed)
                    if h >= INF:
                        continue
                    g_best[nxt] = g + 1
                    parent[nxt] = (cur, (p, edge))
                    heapq.heappush(frontier, (g + 1 + weight * h, next(tie), g + 1, nxt))
    return None


@dataclass
class Episode:
    solved: bool
    skills: int  # fold_over calls made
    failures: int  # fold_over calls that failed
    replans: int
    expanded: int
    gave_up: bool = False  # the planner proved no hexagon is reachable


def run_scripted(world: GridWorld, max_skills: int = 200) -> Episode:
    """Plan, execute through the skills layer, replan after any failure."""
    skills = failures = replans = expanded = 0
    dead: set[int] = set()
    while skills < max_skills:
        if world.get_state()["hexagon"]:
            return Episode(True, skills, failures, replans, expanded)
        occ = world.occupancy()
        fixed = frozenset(world.positions[b] for b in dead)
        p = plan(occ, fixed)
        if p is None:
            return Episode(False, skills, failures, replans, expanded, gave_up=True)
        expanded += p.expanded
        for pos, edge in p.moves:
            bot = world.positions.index(pos)
            skills += 1
            r = fold_over(world, bot, edge)
            if not r.ok:
                failures += 1
                if r.error == "no reply":
                    dead.add(bot)
                replans += 1
                break
        else:
            continue
    return Episode(bool(world.get_state()["hexagon"]), skills, failures, replans, expanded)


# ---------------------------------------------------------------- start layouts


def scattered_start(n: int = 6, rng: random.Random | None = None, balanced: bool = True) -> list[Pos]:
    """A random connected blob of ``n`` bots on the floor that is not already a hexagon.

    ``balanced`` keeps only blobs with as many up as down triangles: for six bots,
    exactly the starts that can become a hexagon.
    """
    rng = rng or random.Random()
    while True:
        cells = [(0, 0, 0)]
        while len(cells) < n:
            c = rng.choice(cells)
            nb = rng.choice(neighbours(c))
            if nb not in cells:
                cells.append(nb)
        occ = [(c, 0) for c in cells]
        if balanced and 2 * sum(c[2] for c in cells) != n:
            continue
        if not find_hexagon(frozenset(occ)):
            return occ


def line_start(n: int = 6) -> list[Pos]:
    """``n`` bots in a straight strip."""
    cells = [(0, 0, 0)]
    while len(cells) < n:
        c = cells[-1]
        cells.append(neighbours(c)[1] if c[2] == 0 else neighbours(c)[1])
    return [(c, 0) for c in cells]
