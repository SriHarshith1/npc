"""One autoresearch experiment: score the edited brain, keep it or revert it.

The coding agent runs this after every edit to ``swarm/brain.py``:

    python -m research.run_experiment -m "shorter state: drop legal_folds for bots under others"
    python -m research.run_experiment --baseline     # first run: score the current brain
    python -m research.run_experiment --status       # best score and the last experiments

Steps:
1. Refuse unless the only changed file is ``swarm/brain.py``.
2. Screen on the quick suite (visible scenarios only). Not better than the best quick
   score: revert.
3. Confirm on the full suite. Visible score not better than the best: revert.
4. Held-out score (never printed) fell by more than 2 points against the best brain's
   while the visible score rose: revert, and stop the loop (exit code 3). That is the
   overfitting signal the plan says to stop on.
5. Otherwise keep: commit ``swarm/brain.py`` with the scores in the message.

Every experiment, kept or not, gets a line in ``research/results.log``; the file is
committed along with the next kept change.
Exit codes: 0 kept, 1 reverted, 2 refused (bad tree or brain crashed), 3 stop the loop.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRAIN = "swarm/brain.py"
LOG = ROOT / "research" / "results.log"
BEST = ROOT / "research" / "best.json"  # visible scores of the kept brain (agent may read)
HELDOUT = ROOT / "research" / ".heldout.json"  # held-out score (gitignored; agent must not read)
OVERFIT_DROP = 2.0
LOG_HEADER = "time\tcommit\tquick\tfull\theldout_ok\ttokens\tresult\tdescription\n"


def git(*args: str, check: bool = True) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=check, capture_output=True, text=True).stdout.strip()


def changed_files() -> list[str]:
    """Tracked files that differ from HEAD, staged or not (new untracked files are ignored)."""
    out = git("diff", "--name-only", "HEAD")
    return sorted(set(out.splitlines()) - {"research/results.log", ""})


def read_json(p: Path, default):
    return json.loads(p.read_text()) if p.exists() else default


def append_log(commit: str, quick, full, heldout_ok, tokens, result: str, desc: str) -> None:
    if not LOG.exists():
        LOG.write_text(LOG_HEADER)
    fmt = lambda x: "-" if x is None else (f"{x:.2f}" if isinstance(x, float) else str(x))  # noqa: E731
    with LOG.open("a") as f:
        f.write("\t".join([time.strftime("%Y-%m-%d %H:%M"), commit, fmt(quick), fmt(full), fmt(heldout_ok),
                           fmt(tokens), result, desc.replace("\t", " ").replace("\n", " ")]) + "\n")


def score_brain(brain_factory, quick: bool) -> tuple[float, float | None, int]:
    """(visible score, held-out score or None, tokens). Quick runs skip held-out scenarios."""
    from swarm import eval as ev

    suite = ev.load_suite()
    if quick:
        suite = [s for s in suite if s["quick"] and not s["held_out"]]
    rep = ev.evaluate(brain_factory(), suite)
    tokens = sum(r.tokens for r in rep.records)
    heldout = rep.score(True) if not quick else None
    return rep.score(False), heldout, tokens


def default_factory(args):
    def make():
        from swarm.brain import LocalBrain

        kw = {"model": args.model} if args.model else {}
        return LocalBrain(url=args.ollama_url, **kw)

    return make


def run(args, factory) -> int:
    best = read_json(BEST, None)
    hidden = read_json(HELDOUT, {})

    files = changed_files()
    if args.baseline:
        if files:
            print(f"refused: commit or discard these first: {', '.join(files)}")
            return 2
    elif files != [BRAIN]:
        print(f"refused: an experiment may change only {BRAIN}; changed: {', '.join(files) or 'nothing'}")
        if any(f != BRAIN for f in files):
            print("Discard the other changes (git checkout -- <file>) and try again.")
        return 2
    if not args.baseline and best is None:
        print("refused: no baseline yet. Stash your edit, run with --baseline, then reapply it.")
        return 2

    desc = "baseline" if args.baseline else (args.message or "(no description)")
    try:
        quick, _, qtok = score_brain(factory, quick=True)
    except Exception as e:  # a broken brain is a failed experiment, not a crash of the loop
        print(f"brain crashed on the quick suite: {type(e).__name__}: {e}")
        if not args.baseline:
            git("checkout", "--", BRAIN)
        append_log("-", None, None, None, None, "crashed", desc)
        return 2
    print(f"quick suite (visible): {quick:.2f}" + ("" if best is None else f"   best {best['quick']:.2f}"))

    if not args.baseline and quick <= best["quick"]:
        git("checkout", "--", BRAIN)
        append_log("-", quick, None, None, qtok, "reverted (quick)", desc)
        print("reverted: not better on the quick suite")
        return 1

    full, heldout, ftok = score_brain(factory, quick=False)
    print(f"full suite (visible): {full:.2f}" + ("" if best is None else f"   best {best['full']:.2f}"))

    if not args.baseline and full <= best["full"]:
        git("checkout", "--", BRAIN)
        append_log("-", quick, full, None, ftok, "reverted (full)", desc)
        print("reverted: not better on the full suite")
        return 1

    if not args.baseline and heldout < hidden.get("heldout", 0.0) - OVERFIT_DROP:
        git("checkout", "--", BRAIN)
        append_log("-", quick, full, False, ftok, "STOP: overfitting", desc)
        print("STOP: the visible score rose but the held-out score fell. Reverted. "
              "End the loop and report to the human; do not keep tuning.")
        return 3

    BEST.write_text(json.dumps({"quick": quick, "full": full, "tokens": ftok, "description": desc}, indent=1) + "\n")
    HELDOUT.write_text(json.dumps({"heldout": heldout}) + "\n")
    # results.log is not in this commit: it rides along with the next kept change, so the
    # hash written here stays the commit that holds this brain.
    git("add", BRAIN, str(BEST.relative_to(ROOT)))
    if LOG.exists():
        git("add", str(LOG.relative_to(ROOT)))
    msg = f"autoresearch: {desc}\n\nquick {quick:.2f}, full {full:.2f} (visible scores)"
    git("commit", "-q", "-m", msg)
    append_log(git("rev-parse", "--short", "HEAD"), quick, full, True, ftok,
               "baseline" if args.baseline else "kept", desc)
    print(f"kept: committed as {git('rev-parse', '--short', 'HEAD')}")
    return 0


def status() -> None:
    best = read_json(BEST, None)
    if best is None:
        print("no baseline yet: run with --baseline")
        return
    print(f"best: quick {best['quick']:.2f}, full {best['full']:.2f}, tokens {best['tokens']}  ({best['description']})")
    if LOG.exists():
        lines = LOG.read_text().splitlines()[1:]
        kept = sum("\tkept\t" in l for l in lines)
        print(f"{len(lines)} experiments, {kept} kept. Last 10:")
        for l in lines[-10:]:
            print("  " + l)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-m", "--message", help="one line: what this experiment changed and why")
    ap.add_argument("--baseline", action="store_true", help="score and record the current brain")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--model", help="Ollama model (default qwen3:8b)")
    ap.add_argument("--ollama-url", default="http://localhost:11434")
    args = ap.parse_args(argv)
    if args.status:
        status()
        return 0
    from swarm.eval import _ollama_ready

    if not _ollama_ready(args.ollama_url, args.model or "qwen3:8b"):
        return 2
    return run(args, default_factory(args))


if __name__ == "__main__":
    sys.exit(main())
