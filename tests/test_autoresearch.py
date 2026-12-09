import json
import subprocess
from argparse import Namespace

import pytest

import research.run_experiment as rx


@pytest.fixture
def repo(tmp_path, monkeypatch):
    def sh(*a):
        subprocess.run(a, cwd=tmp_path, check=True, capture_output=True)

    sh("git", "init", "-q")
    sh("git", "config", "user.email", "t@example.com")
    sh("git", "config", "user.name", "t")
    (tmp_path / "swarm").mkdir()
    (tmp_path / "research").mkdir()
    (tmp_path / "swarm" / "brain.py").write_text("v = 0\n")
    (tmp_path / "other.py").write_text("x = 0\n")
    sh("git", "add", ".")
    sh("git", "commit", "-q", "-m", "init")
    monkeypatch.setattr(rx, "ROOT", tmp_path)
    monkeypatch.setattr(rx, "LOG", tmp_path / "research" / "results.log")
    monkeypatch.setattr(rx, "BEST", tmp_path / "research" / "best.json")
    monkeypatch.setattr(rx, "HELDOUT", tmp_path / "research" / ".heldout.json")
    return tmp_path


def scores(monkeypatch, quick, full=None, heldout=None):
    def fake(factory, quick_run):
        return (quick, None, 10) if quick_run else (full, heldout, 100)

    monkeypatch.setattr(rx, "score_brain", lambda f, quick: fake(f, quick))


def run(msg=None, baseline=False):
    return rx.run(Namespace(message=msg, baseline=baseline), factory=None)


def brain(repo):
    return (repo / "swarm" / "brain.py").read_text()


def commits(repo):
    return subprocess.run(["git", "log", "--oneline"], cwd=repo, capture_output=True, text=True).stdout.splitlines()


def test_full_cycle(repo, monkeypatch):
    scores(monkeypatch, 50.0, 60.0, 55.0)
    assert run(baseline=True) == 0
    assert json.loads((repo / "research" / "best.json").read_text())["full"] == 60.0

    # Worse on the quick suite: reverted without running the full suite.
    (repo / "swarm" / "brain.py").write_text("v = 1\n")
    scores(monkeypatch, 49.0)
    assert run("worse") == 1 and brain(repo) == "v = 0\n"

    # Better on quick, not on full: reverted.
    (repo / "swarm" / "brain.py").write_text("v = 2\n")
    scores(monkeypatch, 51.0, 60.0, 55.0)
    assert run("same full") == 1 and brain(repo) == "v = 0\n"

    # Better on both: kept and committed.
    (repo / "swarm" / "brain.py").write_text("v = 3\n")
    scores(monkeypatch, 52.0, 62.0, 56.0)
    n = len(commits(repo))
    assert run("better") == 0 and brain(repo) == "v = 3\n" and len(commits(repo)) == n + 1

    # Visible up, held-out down by more than 2: reverted and the loop is told to stop.
    (repo / "swarm" / "brain.py").write_text("v = 4\n")
    scores(monkeypatch, 53.0, 64.0, 50.0)
    out = run("overfit")
    assert out == 3 and brain(repo) == "v = 3\n"

    log = (repo / "research" / "results.log").read_text()
    for word in ("baseline", "reverted (quick)", "reverted (full)", "kept", "STOP: overfitting"):
        assert word in log
    assert "55.0" not in log and "56.0" not in log  # held-out scores never reach the log


def test_refuses_changes_outside_brain(repo, monkeypatch):
    scores(monkeypatch, 50.0, 60.0, 55.0)
    run(baseline=True)
    (repo / "other.py").write_text("x = 1\n")
    (repo / "swarm" / "brain.py").write_text("v = 9\n")
    assert run("sneaky") == 2
    assert (repo / "other.py").read_text() == "x = 1\n"  # left for the human to see


def test_needs_baseline_first(repo, monkeypatch):
    scores(monkeypatch, 50.0, 60.0, 55.0)
    (repo / "swarm" / "brain.py").write_text("v = 1\n")
    assert run("no baseline") == 2


def test_crashing_brain_is_reverted(repo, monkeypatch):
    scores(monkeypatch, 50.0, 60.0, 55.0)
    run(baseline=True)
    (repo / "swarm" / "brain.py").write_text("v = (\n")

    def boom(f, quick):
        raise SyntaxError("bad brain")

    monkeypatch.setattr(rx, "score_brain", boom)
    assert run("broken") == 2 and brain(repo) == "v = 0\n"
