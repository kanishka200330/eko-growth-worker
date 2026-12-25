"""
MEMORY: the worker's durable state in SQLite (a single file, easy to inspect).

Tables
  interventions  every action taken, its plan, follow-up date and measured outcome
  messages       every contact attempt (for frequency caps and audit)
  escalations    cases handed to humans, with reason and evidence
  facts          things learnt about a partner (opt-out, survey answer, bad channel ...)
  trace          append-only event log of every decision (also written to JSONL)
"""
from __future__ import annotations

import json


def _np(o):
    return o.item() if hasattr(o, "item") else str(o)
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS interventions (
  id INTEGER PRIMARY KEY, pid TEXT, day INTEGER, cause TEXT, action TEXT, channel TEXT,
  confidence REAL, plan TEXT, status TEXT, followup_day INTEGER, baseline TEXT,
  outcome TEXT, idempotency_key TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS messages (pid TEXT, day INTEGER, channel TEXT, action TEXT, ok INTEGER);
CREATE TABLE IF NOT EXISTS escalations (
  id INTEGER PRIMARY KEY, pid TEXT, day INTEGER, kind TEXT, priority TEXT, reason TEXT,
  card TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS facts (pid TEXT, key TEXT, value TEXT, day INTEGER, PRIMARY KEY (pid, key));
CREATE TABLE IF NOT EXISTS trace (day INTEGER, event TEXT, pid TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS ix_int_pid ON interventions(pid);
CREATE INDEX IF NOT EXISTS ix_msg_pid ON messages(pid, day);
"""


class Memory:
    def __init__(self, path: str | Path = ":memory:", trace_jsonl: str | Path | None = None):
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)
        self.trace_path = Path(trace_jsonl) if trace_jsonl else None
        if self.trace_path:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            self.trace_path.write_text("")

    # ---------------------------------------------------------------- trace
    def trace(self, day: int, event: str, pid: str | None = None, **data):
        payload = json.dumps(data, default=_np)
        self.db.execute("INSERT INTO trace VALUES (?,?,?,?)", (day, event, pid, payload))
        if self.trace_path:
            with self.trace_path.open("a") as f:
                f.write(json.dumps({"day": day, "event": event, "pid": pid, **data}, default=_np) + "\n")

    # ---------------------------------------------------------------- facts
    def set_fact(self, pid, key, value, day):
        self.db.execute("INSERT OR REPLACE INTO facts VALUES (?,?,?,?)", (pid, key, str(value), day))

    def facts(self, pid) -> dict:
        rows = self.db.execute("SELECT key, value, day FROM facts WHERE pid=?", (pid,)).fetchall()
        out = {k: v for k, v, _ in rows}
        for k, _, d in rows:
            out[f"{k}_day"] = d
        return out

    # ---------------------------------------------------------------- interventions
    def add_intervention(self, plan: dict, confidence: float, day: int, baseline: dict, key: str) -> int | None:
        try:
            cur = self.db.execute(
                "INSERT INTO interventions (pid, day, cause, action, channel, confidence, plan, status,"
                " followup_day, baseline, idempotency_key) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (plan["pid"], day, plan["cause"], plan["action"], plan["channel"], confidence,
                 json.dumps(plan, default=_np), "active", plan["followup_day"], json.dumps(baseline, default=_np), key))
            return cur.lastrowid
        except sqlite3.IntegrityError:   # same action for same partner in same cycle: duplicate, skip
            return None

    def due_followups(self, day: int) -> list[dict]:
        rows = self.db.execute("SELECT id, pid, day, cause, action, baseline FROM interventions"
                               " WHERE status='active' AND followup_day<=?", (day,)).fetchall()
        return [{"id": r[0], "pid": r[1], "day": r[2], "cause": r[3], "action": r[4], "baseline": json.loads(r[5])}
                for r in rows]

    def close_intervention(self, iid: int, outcome: dict):
        self.db.execute("UPDATE interventions SET status='closed', outcome=? WHERE id=?",
                        (json.dumps(outcome, default=_np), iid))

    def mark_intervention(self, iid: int, status: str):
        self.db.execute("UPDATE interventions SET status=? WHERE id=?", (status, iid))

    def active_intervention(self, pid: str) -> bool:
        return self.db.execute("SELECT 1 FROM interventions WHERE pid=? AND status='active' LIMIT 1",
                               (pid,)).fetchone() is not None

    def last_action_day(self, pid: str) -> int | None:
        r = self.db.execute("SELECT MAX(day) FROM interventions WHERE pid=? AND action!='diagnostic_survey'",
                            (pid,)).fetchone()
        return r[0]

    def failed_attempts(self, pid: str) -> int:
        """Consecutive failed interventions since the last success."""
        rows = self.db.execute("SELECT outcome FROM interventions WHERE pid=? AND status='closed'"
                               " AND action!='diagnostic_survey' ORDER BY day DESC", (pid,)).fetchall()
        n = 0
        for (o,) in rows:
            if json.loads(o).get("success"):
                break
            n += 1
        return n

    def tried_actions(self, pid: str, cause: str) -> set[str]:
        rows = self.db.execute("SELECT action FROM interventions WHERE pid=? AND cause=?", (pid, cause)).fetchall()
        return {r[0] for r in rows}

    def history(self, pid: str, n: int = 3) -> list[dict]:
        rows = self.db.execute("SELECT day, cause, action, status, outcome FROM interventions WHERE pid=?"
                               " ORDER BY day DESC LIMIT ?", (pid, n)).fetchall()
        return [{"day": d, "cause": c, "action": a, "status": s, "success": (json.loads(o) or {}).get("success") if o else None}
                for d, c, a, s, o in rows]

    def skill_counts(self, cause: str, action: str) -> tuple[int, int]:
        rows = self.db.execute("SELECT outcome FROM interventions WHERE cause=? AND action=? AND status='closed'",
                               (cause, action)).fetchall()
        s = sum(1 for (o,) in rows if json.loads(o).get("success"))
        return s, len(rows) - s

    # ---------------------------------------------------------------- messages
    def log_message(self, pid, day, channel, action, ok):
        self.db.execute("INSERT INTO messages VALUES (?,?,?,?,?)", (pid, day, channel, action, int(ok)))

    def messages_in_window(self, pid, day, days=7) -> int:
        return self.db.execute("SELECT COUNT(*) FROM messages WHERE pid=? AND ok=1 AND day>? AND channel!='field_visit'",
                               (pid, day - days)).fetchone()[0]

    # ---------------------------------------------------------------- escalations
    def escalate(self, pid, day, kind, priority, reason, card) -> int:
        cur = self.db.execute("INSERT INTO escalations (pid, day, kind, priority, reason, card, status)"
                              " VALUES (?,?,?,?,?,?, 'open')", (pid, day, kind, priority, reason, card))
        return cur.lastrowid

    def open_escalation(self, pid) -> bool:
        return self.db.execute("SELECT 1 FROM escalations WHERE pid=? AND status='open' AND kind!='approval'"
                               " LIMIT 1", (pid,)).fetchone() is not None

    def close_escalations(self, day, older_than=14):
        # human teams close cases after their SLA; fraud reviews stay with the risk team (never auto-closed)
        self.db.execute("UPDATE escalations SET status='closed' WHERE status='open' AND kind!='fraud_review'"
                        " AND day<=?", (day - older_than,))

    def table(self, name: str):
        import pandas as pd
        return pd.read_sql_query(f"SELECT * FROM {name}", self.db)
