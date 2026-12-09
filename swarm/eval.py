"""The locked eval: a fixed scenario suite and one score for any brain.

    python -m swarm.eval                         # scripted and random brains
    python -m swarm.eval --brain local --quick   # local Ollama model (qwen3:8b) on the quick suite
    python -m swarm.eval --brain local --model qwen3:4b
    python -m swarm.eval --brain llm --quick     # Claude (needs an API key; costs money)
    python -m swarm.eval --write-suite           # regenerate evals/scenarios.json (changes the lock)

Nothing that changes the brain may edit this file or ``evals/scenarios.json``:
``SUITE_SHA256`` pins the suite, and the run refuses to score a suite that differs.

Score (0-100), from the plan's metrics:
    60 × success rate (hexagon formed, or correctly gave up on an impossible start)
  + 15 × efficiency (fewest possible folds ÷ brain's folds, capped at 1, on solved runs)
  + 10 × (1 − invalid action rate)
  + 15 × recovery rate (success on the recover and noisy groups)
LLM calls and tokens are reported beside the score, not inside it.
About 20% of scenarios are held out: autoresearch sees only the visible score.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path

from swarm import skills as skills_mod
from swarm.planner import line_start, plan, run_scripted, scattered_start
from swarm.world import GridWorld

SUITE_PATH = Path(__file__).resolve().parent.parent / "evals" / "scenarios.json"
SUITE_SHA256 = "d66bc418db4b8e8e87ca2c5c3ebc8d50ff35a0f7c1621aa77eea233833946891"
MAX_SKILLS = 60


# ---------------------------------------------------------------- the suite


def _pos_list(positions) -> list:
    return [[list(c), z] for c, z in positions]


def build_suite() -> list[dict]:
    """Deterministic scenario list. Only run when deliberately re-locking the suite."""
    rng = random.Random(20261209)
    out: list[dict] = []

    def add(name, group, start, possible=True, **world):
        out.append({"name": name, "group": group, "start": _pos_list(start), "possible": possible,
                    "world": {"seed": len(out), **world}})

    for k in range(12):
        add(f"form-scattered-{k}", "form", scattered_start(rng=rng))
    add("form-line", "form", line_start())
    for k in range(6):
        add(f"recover-slip-{k}", "recover", scattered_start(rng=rng), fail_rate=0.2)
    k = 0
    while k < 6:
        start = scattered_start(rng=rng)
        dead = rng.randrange(6)
        w = GridWorld([tuple(p) for p in start], dead={dead})
        if run_scripted(w).solved:  # keep only starts the hexagon can still include the dead bot in
            add(f"recover-dead-{k}", "recover", start, dead=[dead])
            k += 1
    for k in range(6):
        add(f"noisy-drops-{k}", "noisy", scattered_start(rng=rng), drop_rate=0.15)
    for k in range(5):
        add(f"limits-lopsided-{k}", "limits", _lopsided(rng),
            possible=False)
    for i, s in enumerate(out):
        s["held_out"] = i % 5 == 4
        s["quick"] = i % 4 == 0
    return out


def _lopsided(rng: random.Random) -> list:
    while True:
        s = scattered_start(rng=rng, balanced=False)
        if sum(c[2] for c, _ in s) != 3:
            return s


def _canonical(suite: list[dict]) -> str:
    return json.dumps(suite, sort_keys=True, separators=(",", ":"))


def load_suite() -> list[dict]:
    suite = json.loads(SUITE_PATH.read_text())
    digest = hashlib.sha256(_canonical(suite).encode()).hexdigest()
    if digest != SUITE_SHA256:
        raise RuntimeError(f"scenario suite changed (sha256 {digest[:12]}…, locked {SUITE_SHA256[:12]}…); refusing to score")
    return suite


def make_world(s: dict) -> GridWorld:
    w = s["world"]
    return GridWorld(
        [(tuple(c), z) for c, z in s["start"]],
        fail_rate=w.get("fail_rate", 0.0),
        drop_rate=w.get("drop_rate", 0.0),
        dead=set(w.get("dead", [])),
        seed=w["seed"],
    )


# ---------------------------------------------------------------- scoring


class _CountingFold:
    """Wraps skills.fold_over to count calls and rejections without the brain noticing."""

    def __init__(self):
        self.calls = 0
        self.invalid = 0
        self.ok = 0
        self._orig = skills_mod.fold_over

    def __call__(self, world, bot, edge):
        r = self._orig(world, bot, edge)
        self.calls += 1
        self.ok += r.ok
        self.invalid += (not r.ok) and not r.retryable
        return r


@dataclass
class RunRecord:
    name: str
    group: str
    held_out: bool
    success: bool
    folds: int  # successful folds
    calls: int  # fold_over calls
    invalid: int
    reference: int | None  # scripted planner's folds on the clean version
    llm_calls: int = 0
    tokens: int = 0
    seconds: float = 0.0


@dataclass
class Report:
    records: list[RunRecord] = field(default_factory=list)

    def subset(self, held_out: bool | None) -> list[RunRecord]:
        return [r for r in self.records if held_out is None or r.held_out == held_out]

    def score(self, held_out: bool | None = False) -> float:
        rs = self.subset(held_out)
        if not rs:
            return 0.0
        success = sum(r.success for r in rs) / len(rs)
        solved = [r for r in rs if r.success and r.reference is not None and r.folds > 0]
        eff = statistics.mean(min(1.0, r.reference / r.folds) for r in solved) if solved else 0.0
        calls = sum(r.calls for r in rs)
        invalid = sum(r.invalid for r in rs) / calls if calls else 0.0
        rec = [r for r in rs if r.group in ("recover", "noisy")]
        recovery = sum(r.success for r in rec) / len(rec) if rec else 0.0
        return 60 * success + 15 * eff + 10 * (1 - invalid) + 15 * recovery

    def summary(self) -> str:
        lines = []
        for g in ("form", "recover", "noisy", "limits"):
            rs = [r for r in self.records if r.group == g]
            if rs:
                lines.append(f"  {g:8s} {sum(r.success for r in rs)}/{len(rs)}")
        calls = sum(r.calls for r in self.records)
        lines.append(f"  invalid actions {sum(r.invalid for r in self.records)}/{calls}, "
                     f"LLM calls {sum(r.llm_calls for r in self.records)}, tokens {sum(r.tokens for r in self.records)}")
        lines.append(f"  score: visible {self.score(False):.1f}, held-out {self.score(True):.1f}, all {self.score(None):.1f}")
        return "\n".join(lines)


def reference_folds(s: dict) -> int | None:
    """Fewest folds to a hexagon with no failures: unweighted A* (the scripted brain uses weighted A*)."""
    if not s["possible"]:
        return None
    start = frozenset((tuple(c), z) for c, z in s["start"])
    fixed = frozenset(p for b, p in enumerate((tuple(c), z) for c, z in s["start"]) if b in s["world"].get("dead", []))
    p = plan(start, fixed, weight=1.0, max_nodes=200_000)
    return len(p.moves) if p else None


def evaluate(brain, suite: list[dict], quick: bool = False, log=None) -> Report:
    import swarm.brain as brain_mod

    report = Report()
    for s in suite:
        if quick and not s["quick"]:
            continue
        world = make_world(s)
        counter = _CountingFold()
        # Route every fold_over the brain makes through the counter.
        saved = (brain_mod.fold_over, skills_mod.fold_over)
        brain_mod.fold_over = skills_mod.fold_over = counter
        import swarm.planner as planner_mod
        saved_planner = planner_mod.fold_over
        planner_mod.fold_over = counter
        t0 = time.time()
        try:
            res = brain.run(world, max_skills=MAX_SKILLS)
        finally:
            brain_mod.fold_over, skills_mod.fold_over = saved
            planner_mod.fold_over = saved_planner
        formed = world.get_state()["hexagon"] is not None
        success = formed if s["possible"] else (res.gave_up and not formed)
        rec = RunRecord(s["name"], s["group"], s["held_out"], success, counter.ok, counter.calls, counter.invalid,
                        reference_folds(s), res.llm_calls, res.input_tokens + res.output_tokens, time.time() - t0)
        report.records.append(rec)
        if log:
            log(rec)
    return report


def _ollama_ready(url: str, model: str) -> bool:
    """Check Ollama is up and has the model, and say how to fix it if not."""
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/tags", timeout=5) as r:
            names = {m["name"] for m in json.loads(r.read()).get("models", [])}
    except (urllib.error.URLError, OSError):
        print(f"Ollama isn't answering at {url}. Start it with `ollama serve` (or open the Ollama app).")
        return False
    if model not in names and f"{model}:latest" not in names:
        print(f"Ollama doesn't have {model}. Get it with `ollama pull {model}`.")
        return False
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--brain", choices=["scripted", "random", "local", "llm", "all"], default="all")
    ap.add_argument("--model", help="model for --brain local or llm (defaults: qwen3:8b, claude-opus-5-5)")
    ap.add_argument("--ollama-url", default="http://localhost:11434")
    ap.add_argument("--quick", action="store_true", help="the 10-scenario screening suite")
    ap.add_argument("--write-suite", action="store_true", help="regenerate the scenario file and print its hash")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    if args.write_suite:
        suite = build_suite()
        SUITE_PATH.parent.mkdir(exist_ok=True)
        SUITE_PATH.write_text(json.dumps(suite, indent=1, sort_keys=True) + "\n")
        print(f"wrote {len(suite)} scenarios; SUITE_SHA256 = {hashlib.sha256(_canonical(suite).encode()).hexdigest()}")
        return

    from swarm.brain import LLMBrain, LocalBrain, RandomBrain, ScriptedBrain

    suite = load_suite()
    names = ["scripted", "random", "llm"] if args.brain == "all" else [args.brain]
    for name in names:
        if name == "llm" and args.brain == "all":
            continue  # costs money: only on request
        if name == "local":
            if not _ollama_ready(args.ollama_url, args.model or "qwen3:8b"):
                return
            brain = LocalBrain(**({"model": args.model} if args.model else {}), url=args.ollama_url)
        elif name == "llm":
            brain = LLMBrain(**({"model": args.model} if args.model else {}))
        else:
            brain = {"scripted": ScriptedBrain, "random": RandomBrain}[name]()
        log = (lambda r: print(f"    {r.name:22s} {'ok ' if r.success else 'FAIL'} folds {r.folds} "
                                f"calls {r.calls} invalid {r.invalid}")) if args.verbose else None
        rep = evaluate(brain, suite, quick=args.quick, log=log)
        print(f"{name} brain ({len(rep.records)} scenarios)")
        print(rep.summary())


if __name__ == "__main__":
    main()
