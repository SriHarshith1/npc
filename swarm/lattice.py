"""Triangular lattice geometry.

The plane is tiled by parallelograms on the basis e1 = (1, 0), e2 = (1/2, √3/2).
Each parallelogram (i, j) holds two triangles: up (o = 0) and down (o = 1).

    up (i, j, 0)   corners (i, j), (i+1, j), (i, j+1)
    down (i, j, 1) corners (i+1, j), (i+1, j+1), (i, j+1)

Corners are integer lattice points ("vertices"). Each triangle has three edges,
numbered 0–2; ``neighbours(cell)[k]`` is the triangle across edge k.
"""

from __future__ import annotations

import math

Cell = tuple[int, int, int]  # (i, j, o)
Vertex = tuple[int, int]


def neighbours(c: Cell) -> list[Cell]:
    """The three triangles sharing an edge with ``c``, indexed by edge number."""
    i, j, o = c
    if o == 0:
        return [(i, j - 1, 1), (i, j, 1), (i - 1, j, 1)]
    return [(i, j, 0), (i + 1, j, 0), (i, j + 1, 0)]


def corners(c: Cell) -> list[Vertex]:
    i, j, o = c
    if o == 0:
        return [(i, j), (i + 1, j), (i, j + 1)]
    return [(i + 1, j), (i + 1, j + 1), (i, j + 1)]


def _cube(c: Cell) -> tuple[int, int, int]:
    """Coordinates in which edge neighbours differ by exactly 1 in one axis."""
    i, j, o = c
    return (i, j, 2 - i - j - o)


def distance(a: Cell, b: Cell) -> int:
    """Number of edge crossings on the shortest path between two triangles."""
    return sum(abs(x - y) for x, y in zip(_cube(a), _cube(b)))


def hexagon(v: Vertex) -> list[Cell]:
    """The six triangles around vertex ``v``, in ring order."""
    x, y = v
    return [(x, y, 0), (x, y - 1, 1), (x, y - 1, 0), (x - 1, y - 1, 1), (x - 1, y, 0), (x - 1, y, 1)]


def vertex_xy(v: Vertex) -> tuple[float, float]:
    x, y = v
    return (x + 0.5 * y, y * math.sqrt(3) / 2)


def center(c: Cell) -> tuple[float, float]:
    pts = [vertex_xy(v) for v in corners(c)]
    return (sum(p[0] for p in pts) / 3, sum(p[1] for p in pts) / 3)
