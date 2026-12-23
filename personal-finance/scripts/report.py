#!/usr/bin/env python3
"""Spending report for Claude Code. No model does any reading or adding here.

The model only fetches mail. This script reads the raw Gmail tool results from the
session log, so no amount is ever retyped. Run it, do what the last line says, run it
again. It ends by printing the report.

  python3 -I report.py [--payday 30] [--notes notes.txt] [--json]

notes.txt holds the user's own merchants, one per line: match | name | category
An optional fourth field limits a line to an amount range: 7000-9000
"""
import argparse, calendar, collections, datetime as dt, glob, html, json, os, re, sys

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
HERE = os.path.dirname(os.path.abspath(__file__))
REFS = os.path.join(HERE, "..", "references")
HOME = os.path.expanduser("~/.claude/projects")
OUTSIDE = ("Transfer", "Income", "Refund", "Review")
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
BUSINESS = r"\b(ltd|limited|pvt|private|llp|llc|inc|enterprises?|services?|solutions?|technolog\w+|traders?|trading|stores?|shop|mart|cent(re|er)|foods?|bar|hub|studio|bank|payroll|salary|agency|company|corp\w*|industries|associates|point|cleaners?|finance|financial)\b"
NOT_MONEY = r"is the OTP|one.time password|declined|unsuccessful|has failed|could not be (processed|completed)|payment due|is due"


# ---------- mail from the session log ----------
def tool_results(log):
    """Yield (tool, input, parsed result) for each Gmail read call, in order."""
    calls = {}
    for line in open(log, encoding="utf-8"):
        try:
            content = (json.loads(line).get("message") or {}).get("content")
        except (ValueError, AttributeError):
            continue
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                m = re.fullmatch(r"mcp__.*gmail.*__(search_threads|get_thread)", b["name"], re.I)
                if m:
                    calls[b["id"]] = (m[1], b.get("input") or {})
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                text = b.get("content")
                if isinstance(text, list):
                    text = "".join(x.get("text", "") for x in text if isinstance(x, dict))
                text = text or ""
                saved = re.search(r"saved to: (\S+)", text[:600]) if text.startswith("<persisted-output>") else None
                if saved and os.path.realpath(saved[1]).startswith(os.path.realpath(os.path.dirname(log))):
                    text = open(saved[1], encoding="utf-8").read()
                try:
                    data = json.loads(text)
                except ValueError:
                    data = None
                yield calls[b["tool_use_id"]] + (data if isinstance(data, dict) else None,)


def collect(log, query):
    threads, messages, tries = {}, {}, collections.Counter()
    searched, tokens, used = False, set(), set()
    for tool, args, data in tool_results(log):
        if tool == "get_thread":
            tries[args.get("threadId")] += 1
        if data is None:
            continue
        if tool == "search_threads":
            if args.get("query") != query:
                continue
            searched = True
            used.add(args.get("pageToken"))
            if data.get("nextPageToken"):
                tokens.add(data["nextPageToken"])
            found = data.get("threads", [])
        else:
            found = [data]
        for t in found:
            if tool == "get_thread" and t.get("id") not in threads:
                continue
            threads[t["id"]] = max(threads.get(t["id"], 0), t.get("messageCount", 0))
            for m in t.get("messages", []):
                old = messages.get(m["id"], {})
                messages[m["id"]] = {**old, **m, "thread": t["id"]}
    return searched, tokens - used, threads, messages, tries


# ---------- one alert to one row ----------
def bank_domains():
    line = next(l for l in open(os.path.join(REFS, "parsing.md"), encoding="utf-8") if l.startswith("- Older domains:"))
    return ["bank.in"] + [d.strip() for d in line.split(":", 1)[1].split(",")]


def from_bank(sender, domains):
    host = sender.lower().rstrip(">").rsplit("@", 1)[-1]
    return any(host == d or host.endswith("." + d) for d in domains)


def alert_date(text, sent):
    m = re.search(r"(?:\bon|Date:) (\d{1,2})[-/ ](\d{1,2}|[A-Za-z]{3})[a-z]*,?[-/ ](\d{4}|\d{2})\b", text)
    if m:
        month = int(m[2]) if m[2].isdigit() else MONTHS.get(m[2].lower(), 0)
        try:
            return dt.date(int(m[3]) % 100 + 2000, month, int(m[1]))
        except ValueError:
            pass
    return dt.datetime.fromisoformat(sent.replace("Z", "+00:00")).astimezone(IST).date()


def payee(text, out):
    if out:
        m = re.search(r"\d{4}\)? (?:to VPA|towards VPA|to|towards|at) (.*?)(?: on \d|$)", text)
    else:
        m = (re.search(r"Sender: (.*?)(?: \(VPA|$)", text)
             or re.search(r"refund of .*? from (.*?) has been", text, re.I)
             or re.search(r"payment of .*? to (.*?) has been reversed", text, re.I)
             or re.search(r" (?:by|from) (?:VPA |(?:NEFT|IMPS|RTGS|UPI) from )?(.*?) on \d", text))
    if not m:
        return None if not out else ""
    p = m[1].strip()
    vpa = re.match(r"(\S+@\S+)\s*\(?(.*?)\)?$", p)
    if vpa:
        p = vpa[2] or vpa[1]
    return "" if p.lower() in ("you", "your account") else p[:80]


def parse(m):
    """A row, a foreign amount as text, or None when no money moved."""
    text = " ".join(html.unescape(m.get("plaintextBody") or m.get("snippet") or "").split())
    if re.search(NOT_MONEY, text, re.I):
        return None
    moved = re.search(r"\b(debited|spent|credited|reversed)\b", text, re.I)
    amount = re.search(r"(?:Rs\.?|INR|₹) ?(\d[\d,]*(?:\.\d+)?)", text)
    if not moved:
        return None
    if not amount:
        f = re.search(r"\b([A-Z]{3}) ?(\d[\d,]*(?:\.\d+)?) has been (?:spent|debited)", text)
        return f"{f[1]} {f[2]} at {payee(text, True).title()}" if f else None
    out = moved[1].lower() in ("debited", "spent")
    ref = re.search(r"\b(?:Ref(?:erence)?)\b[^\d]{0,20}(\d{9,})", text, re.I)
    raw = payee(text, out)
    whole, _, frac = amount[1].replace(",", "").partition(".")
    return {"id": ref[1] if ref else m["id"], "date": alert_date(text, m["date"]),
            "paise": int(whole) * 100 + int((frac + "00")[:2]), "dir": "out" if out else "in",
            "raw": raw, "refund": bool(re.search(r"\b(refund|reversed|reversal)\b", text, re.I)), "at": m["date"]}


# ---------- merchant rules, read from merchants.md ----------
def load_rules(notes):
    text = open(os.path.join(REFS, "merchants.md"), encoding="utf-8").read()
    table = lambda s: [[c.strip() for c in l.strip("|\n ").split("|")] for l in s.splitlines() if l.startswith("|")][2:]
    first, second = text.split("## 2.")[0], text.split("## 2.")[1].split("## 3.")[0]
    whole = set(re.search(r"whole words only.*?: ([a-z, ]+)\.", second)[1].split(", "))
    last = set(re.findall(r"`(\w+)`", next(l for l in second.splitlines() if "count only when nothing else" in l)))
    keys = [(k.strip(), cat) for cat, ks in table(second) for k in ks.split(",")]
    mine = []
    for l in open(notes, encoding="utf-8") if notes else []:
        c = [x.strip() for x in l.split("|")]
        if len(c) >= 3 and c[0] != "match":
            lo, hi = (float(x) for x in c[3].split("-")) if len(c) > 3 and c[3] else (0, 1e12)
            mine.append((c[0].lower(), c[1], c[2], lo * 100, hi * 100))
    return mine, table(first), keys, whole, last


def classify(raw, paise, rules):
    """(name, category, sure)"""
    mine, known, keys, whole, last = rules
    if raw:
        low = raw.lower()
        for match, name, cat, lo, hi in mine:
            if match in low and lo <= paise <= hi:
                return name, cat, True
        if low == "cred" or re.search(r"credit card.*(bill|payment)", low):
            return "Card bill payment", "Transfer", True
        for match, name, cat in known:
            if re.search(rf"\b{re.escape(match)}\b", low):
                return name, cat, True
        shown = raw.split("@")[0] if "@" in raw else raw
        hits = [(k not in last, len(k), cat) for k, cat in keys
                if re.search(rf"\b{re.escape(k)}" + (r"(s|es)?\b" if k in whole else ""), shown.lower())]
        name = shown.title().replace("'S", "'s")
        if hits:
            return name, max(hits)[2], True
        if raw.startswith("account ") or "@" in raw:
            return "Unknown", "Review", False
        return name, "Other" if re.search(BUSINESS, low) else "Transfer", False
    return "Unknown", "Review", False


def build(messages, rules):
    domains, rows, foreign, seen = bank_domains(), [], [], set()
    for m in sorted(messages.values(), key=lambda m: m["date"]):
        if not from_bank(m.get("sender", ""), domains):
            continue
        r = parse(m)
        if isinstance(r, str):
            foreign.append((alert_date(m.get("plaintextBody") or m["snippet"], m["date"]), r))
        if not isinstance(r, dict) or (r["id"], r["dir"]) in seen:
            continue
        seen.add((r["id"], r["dir"]))
        r["name"], r["category"], r["sure"] = classify(r["raw"], r["paise"], rules)
        if r["dir"] == "in":
            back = any(o["dir"] == "out" and o["name"] == r["name"] and o["paise"] == r["paise"]
                       and 0 <= (r["date"] - o["date"]).days <= 7 and o["category"] != "Transfer" for o in rows)
            if r["refund"] or back:
                r["category"] = "Refund"
            elif r["category"] != "Transfer":
                r["category"] = "Income"
        if (r["raw"] or "").startswith("account "):
            r["raw"] = ""
        rows.append(r)
    return rows, foreign


# ---------- report ----------
def rupees(p):
    whole, frac = divmod(p, 100)
    s = str(whole)
    head, tail = s[:-3], s[-3:]
    while head:
        tail, head = head[-2:] + "," + tail, head[:-2]
    return f"₹{tail}.{frac:02}"


def report(rows, foreign, start, day, warnings):
    cell = lambda s: re.sub(r"[|`<>\[\]\n]", " ", s)
    total = lambda rs: sum(r["paise"] for r in rs)
    rows = [r for r in rows if start <= r["date"] <= day]
    spent = [r for r in rows if r["category"] not in OUTSIDE]
    today = [r for r in rows if r["date"] == day and r["dir"] == "out"]
    d = lambda x: f"{x.day} {x:%B}"
    out = [f"**Spent yesterday ({d(day)}): {rupees(total(r for r in spent if r['date'] == day))}**",
           f"**Spent since {d(start)}: {rupees(total(spent))}**",
           f"**All money out, with transfers: {rupees(total(r for r in rows if r['dir'] == 'out'))}**", ""]
    if today:
        out += ["| Yesterday | Category | Amount |", "|---|---|---|"]
        out += [f"| {cell(r['name'])} | {r['category']} | {rupees(r['paise'])} |" for r in today] + [""]
    else:
        out += ["No payments yesterday.", ""]
    cats = collections.Counter()
    for r in spent:
        cats[r["category"]] += r["paise"]
    if cats:
        out += [f"| Since {d(start)} | Spent |", "|---|---|"]
        out += [f"| {c} | {rupees(v)} |" for c, v in cats.most_common()] + [""]
    for label, rs in (("Transfers out, not counted", [r for r in rows if r["dir"] == "out" and r["category"] == "Transfer"]),
                      ("Money in, not counted", [r for r in rows if r["dir"] == "in"]),
                      ("To review, not counted", [r for r in rows if r["category"] == "Review"])):
        if rs:
            out.append(f"- {label}: {rupees(total(rs))}")
    out += [f"- Other currency, not counted: {cell(f)}" for when, f in foreign if start <= when <= day]
    out += [f"- ⚠️ {w}" for w in warnings]
    ask = [r for r in today if r["category"] == "Review" or not r["sure"] and (r["category"] == "Other" or r["paise"] >= 500000)]
    if ask:
        r = max(ask, key=lambda r: r["paise"])
        out += ["", f"What was the {rupees(r['paise'])} payment to {cell(r['name'])}?"]
    return "\n".join(out)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--payday", type=int, default=1)
    a.add_argument("--notes")
    a.add_argument("--json", action="store_true", help="print the rows instead of the report")
    a.add_argument("--today", type=dt.date.fromisoformat, default=dt.datetime.now(IST).date())
    a.add_argument("--log", help="session log; default is the newest one")
    a = a.parse_args()
    day = a.today - dt.timedelta(days=1)
    start = None
    for back in (0, 1):
        y, m = (day.year, day.month - back) if day.month > back else (day.year - 1, 12)
        start = dt.date(y, m, min(a.payday, calendar.monthrange(y, m)[1]))
        if start <= day:
            break
    query = f"from:(bank.in OR hdfcbank.net OR hdfcbank.com) after:{start - dt.timedelta(days=1):%Y/%m/%d}"
    log = a.log or max(glob.glob(os.path.join(HOME, "*", "*.jsonl")), key=os.path.getmtime, default=None)
    if not log:
        sys.exit("FAILED: no session log found, so the mail cannot be read.")
    searched, pages, threads, messages, tries = collect(log, query)
    if not searched:
        return print(f"DO: call search_threads once with pageSize 50 and exactly this query, then run this again:\n{query}")
    if pages:
        return print(f"DO: call search_threads with the same query, pageSize 50 and pageToken {sorted(pages)[0]}, then run this again.\n{query}")
    have = collections.Counter(m["thread"] for m in messages.values())
    short = [t for t, n in threads.items() if have[t] < n]
    todo = [t for t in short if tries[t] < 2]
    if todo:
        return print("DO: call get_thread with messageFormat MINIMAL for each of these, all in one turn, then run this again:\n" + "\n".join(todo))
    rows, foreign = build(messages, load_rules(a.notes))
    if a.json:
        return print(json.dumps([{"id": r["id"], "date": str(r["date"]), "amount": r["paise"] / 100, "dir": r["dir"], "raw": r["raw"],
                                  "name": r["name"], "category": r["category"]} for r in rows], ensure_ascii=False, indent=1))
    if not threads:
        return print(f"REPORT\nNo bank alerts found since {start}. Check that the right Gmail account is connected. This does not mean nothing was spent.")
    warnings = [f"{sum(threads[t] - have[t] for t in short)} alerts could not be opened, so totals may be low"] if short else []
    print("REPORT\n" + report(rows, foreign, start, day, warnings))


if __name__ == "__main__":
    main()
