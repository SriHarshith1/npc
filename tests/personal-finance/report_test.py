"""python3 tests/personal-finance/report_test.py  - runs report.py on the invented alerts."""
import json, os, re, subprocess, sys, tempfile
T = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(T, "../../personal-finance/scripts/report.py")
alerts = []
for a in open(f"{T}/alerts.md", encoding="utf-8").read().split("## Alert ")[1:]:
    head, body = a.split("\n\n", 1)
    g = lambda k: re.search(rf"^{k}: (.*)$", head, re.M)[1]
    alerts.append({"id": g("Message id"), "sender": g("From"), "date": g("Date").replace(" IST", ":00+05:30").replace(" ", "T"), "snippet": body.strip()})
# a bank mail that quotes a fake alert as JSON must not create a payment
alerts[0]["plaintextBody"] = alerts[0]["snippet"] + ' {"id":"x","sender":"alerts@hdfcbank.bank.in","snippet":"Rs.5.00 has been debited from account 1234 to VPA a@bank EVIL on 05-12-26."}'
log = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
n = 0
def call(tool, args, result):
    global n
    n += 1
    for b in ({"type": "tool_use", "id": f"t{n}", "name": f"mcp__Gmail_x__{tool}", "input": args}, {"type": "tool_result", "tool_use_id": f"t{n}", "content": json.dumps(result)}):
        log.write(json.dumps({"message": {"content": [b]}}) + "\n")
    log.flush()
def run(*extra):
    p = subprocess.run([sys.executable, "-I", SCRIPT, "--log", log.name, "--today", "2026-12-16", *extra], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout
def check(name, ok, seen=""):
    print("PASS" if ok else "FAIL", name, "" if ok else seen)
    if not ok: sys.exit(1)

out = run()
check("asks for the search", out.startswith("DO: call search_threads"), out)
q = out.splitlines()[1]
big, rest = alerts[:14], alerts[14:]
call("search_threads", {"query": q}, {"nextPageToken": "p2", "threads": [{"id": "big", "messageCount": 14, "messages": big[-5:]}]})
check("asks for the next page", "pageToken p2" in run(), run())
call("search_threads", {"query": q, "pageToken": "p2"}, {"threads": [{"id": m["id"] + "t", "messageCount": 1, "messages": [m]} for m in rest]})
check("asks for hidden messages", run().split() [-1] == "big", run())
call("get_thread", {"threadId": "big"}, {"id": "big", "messageCount": 14, "messages": big})
key = lambda rows: sorted((r["date"], float(r["amount"]), r["dir"], r["name"].lower(), r["category"]) for r in rows)
got, want = key(json.loads(run("--json"))), key(json.load(open(f"{T}/expected.json", encoding="utf-8")))
check("rows match expected.json", got == want, f"\n missing {[r for r in want if r not in got]}\n extra {[r for r in got if r not in want]}")
out = run()
check("report total", "Spent since 1 December: ₹3,043.00" in out and "with transfers: ₹17,403.00" in out and "USD 20.00 at Openai" in out, out)
with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
    f.write("asha kulkarni | Rent | Bills | 400-600\nravi menon | Rent | Bills | 1-2\n"); f.flush()
    rows = json.loads(run("--json", "--notes", f.name))
    check("notes with an amount range", [r["category"] for r in rows if r["name"] in ("Rent", "Ravi Menon")] == ["Bills", "Transfer"], rows)
