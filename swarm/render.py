"""Draw grid-sim episodes as an SVG filmstrip.

    python -m swarm.render --seed 3 --out docs/p3_example.svg
"""

from __future__ import annotations

import argparse
import random

from swarm.lattice import corners, vertex_xy
from swarm.planner import plan, scattered_start
from swarm.world import Pos, fold_move

SCALE = 34
LEVEL_FILL = ["#4a7fd4", "#e08a3c", "#c94f7c", "#6a4fc9"]


def _frame(positions: list[Pos], moving: int | None, ox: float, oy: float, label: str) -> str:
    out = []
    order = sorted(range(len(positions)), key=lambda b: positions[b][1])  # lower levels first
    for b in order:
        cell, z = positions[b]
        pts = [vertex_xy(v) for v in corners(cell)]
        # Lift stacked bots a little so the stack shows.
        pts = [(ox + x * SCALE + 4 * z, oy - y * SCALE - 4 * z) for x, y in pts]
        stroke = "#111" if b == moving else "#fff"
        width = 3 if b == moving else 1.5
        poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        out.append(f'<polygon points="{poly}" fill="{LEVEL_FILL[min(z, 3)]}" stroke="{stroke}" stroke-width="{width}"/>')
        cx, cy = sum(p[0] for p in pts) / 3, sum(p[1] for p in pts) / 3
        out.append(f'<text x="{cx:.1f}" y="{cy + 4:.1f}" font-size="11" text-anchor="middle" fill="#fff">{b}</text>')
    out.append(f'<text x="{ox - 60}" y="{oy + 70}" font-size="12" fill="#333">{label}</text>')
    return "\n".join(out)


def filmstrip(start: list[Pos], moves: list[tuple[Pos, int]], per_row: int = 4) -> str:
    positions = list(start)
    frames = [(list(positions), None, "start")]
    for k, (pos, edge) in enumerate(moves, 1):
        bot = positions.index(pos)
        m = fold_move(frozenset(positions), pos, edge)
        positions[bot] = m.target
        frames.append((list(positions), bot, f"{k}. bot {bot} {m.kind}s"))
    w, h = 200, 190
    rows = (len(frames) + per_row - 1) // per_row
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w * per_row} {h * rows + 30}" '
             f'font-family="sans-serif">',
             '<rect width="100%" height="100%" fill="#fafafa"/>',
             f'<text x="12" y="20" font-size="13" fill="#333">Scripted planner, {len(moves)} folds. '
             'Blue = floor, orange = on top of another bot; outlined = the bot that just moved.</text>']
    all_xy = [vertex_xy(v) for ps, _, _ in frames for c, _ in ps for v in corners(c)]
    cx = (min(x for x, _ in all_xy) + max(x for x, _ in all_xy)) / 2
    cy = (min(y for _, y in all_xy) + max(y for _, y in all_xy)) / 2
    for k, (ps, mv, label) in enumerate(frames):
        r, c = divmod(k, per_row)
        ox = c * w + w / 2 - cx * SCALE
        oy = 30 + r * h + h / 2 - 15 + cy * SCALE
        parts.append(_frame(ps, mv, ox, oy, label).replace(f'x="{ox - 60}"', f'x="{c * w + 12}"'))
    parts.append("</svg>")
    return "\n".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=3)
    ap.add_argument("--out", default="docs/p3_example.svg")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    best = None
    for _ in range(40):  # pick a start that needs a reasonably long plan
        s = scattered_start(rng=rng)
        p = plan(frozenset(s))
        if best is None or len(p.moves) > len(best[1].moves):
            best = (s, p)
    start, p = best
    with open(args.out, "w") as f:
        f.write(filmstrip(start, p.moves))
    print(f"wrote {args.out}: {len(p.moves)} folds")


if __name__ == "__main__":
    main()
