import json
from types import SimpleNamespace

import pytest

from swarm import eval as ev
from swarm.brain import LLMBrain, RandomBrain, ScriptedBrain, describe_state
from swarm.planner import plan
from swarm.world import GridWorld


class FakeClient:
    """Stands in for anthropic.Anthropic: replays the scripted planner's moves as tool calls."""

    def __init__(self, give_up=False):
        self.give_up = give_up
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(kw)
        last = kw["messages"][-1]["content"]
        text = last if isinstance(last, str) else last[-1]["content"]
        state = json.loads(text.split("tate:\n", 1)[-1])
        occ = frozenset((tuple(b["cell"]), b["level"]) for b in state["bots"])
        usage = SimpleNamespace(input_tokens=100, output_tokens=10)
        if self.give_up:
            block = SimpleNamespace(type="tool_use", id="t1", name="give_up", input={"reason": "parity"})
            return SimpleNamespace(content=[block], stop_reason="tool_use", usage=usage)
        p = plan(occ)
        pos, edge = p.moves[0]
        bot = [(tuple(b["cell"]), b["level"]) for b in state["bots"]].index(pos)
        block = SimpleNamespace(type="tool_use", id=f"t{len(self.requests)}", name="fold_over",
                                input={"bot": bot, "edge": edge})
        return SimpleNamespace(content=[block], stop_reason="tool_use", usage=usage)


def _world():
    return GridWorld([((0, 0, 0), 0), ((0, 0, 1), 0), ((1, 0, 0), 0), ((1, 0, 1), 0), ((2, 0, 0), 0), ((2, 0, 1), 0)])


def test_describe_state_lists_legal_folds():
    s = json.loads(describe_state(_world()))
    assert len(s["bots"]) == 6 and s["legal_folds"] and s["hexagon_formed"] is False


def test_llm_brain_loop_reaches_hexagon_with_fake_client():
    w = _world()
    client = FakeClient()
    r = LLMBrain(client=client).run(w)
    assert w.get_state()["hexagon"] and not r.gave_up
    assert r.llm_calls == len(client.requests) and r.input_tokens == 100 * r.llm_calls
    req = client.requests[0]
    assert req["model"] == "claude-opus-5-5" and {t["name"] for t in req["tools"]} == {"fold_over", "give_up"}


def test_llm_brain_give_up():
    r = LLMBrain(client=FakeClient(give_up=True)).run(_world())
    assert r.gave_up and r.reason == "parity"


def test_suite_is_locked():
    suite = ev.load_suite()
    assert len(suite) == 36
    assert sum(s["held_out"] for s in suite) == 7
    assert {s["group"] for s in suite} == {"form", "recover", "noisy", "limits"}


def test_tampered_suite_is_refused(tmp_path, monkeypatch):
    suite = ev.load_suite()
    suite[0]["start"] = suite[1]["start"]
    p = tmp_path / "s.json"
    p.write_text(json.dumps(suite))
    monkeypatch.setattr(ev, "SUITE_PATH", p)
    with pytest.raises(RuntimeError):
        ev.load_suite()


def test_scripted_beats_random_on_quick_suite():
    suite = ev.load_suite()
    scripted = ev.evaluate(ScriptedBrain(), suite, quick=True).score(None)
    rand = ev.evaluate(RandomBrain(), suite, quick=True).score(None)
    assert scripted > 95 and rand < 50


def test_llm_brain_scores_with_fake_client_on_form_scenarios():
    suite = [s for s in ev.load_suite() if s["group"] == "form"][:3]
    rep = ev.evaluate(LLMBrain(client=FakeClient()), suite)
    assert all(r.success for r in rep.records) and rep.records[0].llm_calls > 0


# ---------------------------------------------------------------- local (Ollama) backend


import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from swarm.brain import LocalBrain


def _fake_ollama(log):
    """A tiny HTTP server that answers /api/chat like Ollama, replaying the planner's moves."""

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            log.append(body)
            last = body["messages"][-1]["content"]
            state = json.loads(last.split("tate:\n", 1)[-1])
            occ = frozenset((tuple(b["cell"]), b["level"]) for b in state["bots"])
            p = plan(occ)
            pos, edge = p.moves[0]
            bot = [(tuple(b["cell"]), b["level"]) for b in state["bots"]].index(pos)
            # Loose types on purpose: some local models send numbers as strings.
            reply = {"message": {"role": "assistant", "content": "",
                                 "tool_calls": [{"function": {"name": "fold_over",
                                                              "arguments": {"bot": str(bot), "edge": edge}}}]},
                     "prompt_eval_count": 50, "eval_count": 5}
            out = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_local_brain_talks_to_ollama_api():
    log = []
    srv = _fake_ollama(log)
    try:
        w = _world()
        r = LocalBrain(url=f"http://127.0.0.1:{srv.server_port}", memory_turns=2).run(w)
    finally:
        srv.shutdown()
    assert w.get_state()["hexagon"] and r.llm_calls == len(log) and r.input_tokens == 50 * r.llm_calls
    first = log[0]
    assert first["model"] == "qwen3:8b" and first["stream"] is False
    assert first["messages"][0]["role"] == "system"
    assert {t["function"]["name"] for t in first["tools"]} == {"fold_over", "give_up"}
    # The window keeps the system prompt, the first state, and at most 2 recent exchanges.
    assert all(sum(m["role"] == "assistant" for m in b["messages"]) <= 2 for b in log)
    assert log[-1]["messages"][-1]["role"] == "tool"
