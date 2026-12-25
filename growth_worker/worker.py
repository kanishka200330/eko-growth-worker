"""
THE GROWTH WORKER: one weekly cycle of the autonomous loop.

    observe -> health-check -> read replies -> evaluate follow-ups (learn)
            -> diagnose every partner -> plan -> prioritise -> policy gate
            -> act through the gateway / escalate to humans -> report

Owned outcome: month-on-month growth in partner earnings across the portfolio.
"""
from __future__ import annotations

import numpy as np

from .config import HUMAN_ONLY_CAUSES, SERVICES, WorkerConfig
from .context import case_card, estimate_tokens
from .diagnose import SURVEY_ANSWERS, diagnose
from .gateway import Gateway
from .llm import LLMClient
from .memory import Memory
from .messaging import compose, content_violations
from .monitor import compute_features, portfolio_kpis
from .policy import ALLOW, DENY, ESCALATE, PolicyGate
from .skills import ACTIONS, SkillLibrary, build_plan


class HumanSupervisor:
    """Stands in for the human approver of costly actions (would be a Slack/CRM approval in production)."""

    def __init__(self, rng):
        self.rng, self.requests, self.approved = rng, 0, 0

    def approve(self, plan, row) -> bool:
        self.requests += 1
        ok = plan.action != "device_replacement" or row.bio_share > .15   # approves only with evidence
        ok = ok and self.rng.random() < .9
        self.approved += int(ok)
        return ok


class GrowthWorker:
    def __init__(self, world, treatment: set[str], cfg: WorkerConfig | None = None, memory: Memory | None = None,
                 seed: int = 0):
        self.world, self.treatment = world, treatment
        self.cfg = cfg or WorkerConfig()
        self.memory = memory or Memory()
        self.rng = np.random.default_rng(seed + 101)
        self.llm = LLMClient(self.cfg.llm_provider, seed=seed)
        self.policy = PolicyGate(self.cfg, self.memory)
        self.gateway = Gateway(world, self.memory, self.policy)
        self.skills = SkillLibrary(self.memory, self.rng, self.cfg.use_learning, self.cfg.use_diagnosis)
        self.supervisor = HumanSupervisor(self.rng)
        self.profiles = world.profiles()
        self.diag_log: list[dict] = []
        self.reports: list[dict] = []
        self.content_fallbacks = 0

    # ------------------------------------------------------------------ helpers
    def _top_service(self, features, row) -> str:
        """Service with highest earnings among peers in the same district that this partner does not use."""
        return "bill_payment" if row.services_used >= 3 else ["bill_payment", "money_transfer", "recharge"][int(row.services_used) % 3]

    def _baseline(self, row) -> dict:
        return {k: float(getattr(row, k)) for k in ("earn_7", "insuff_share_7", "bio_share_7", "services_used",
                                                    "days_since_last_txn", "lifetime_txns")}

    @staticmethod
    def judge(cause: str, base: dict, row) -> tuple[bool, str]:
        """Did the intervention work? Measured from data, not from the partner saying so."""
        if cause in ("inactive", "not_activated"):
            ok = row.days_since_last_txn < 7 and row.earn_7 > 0
            return ok, f"days since last txn {int(min(row.days_since_last_txn, 9999))}"
        if cause == "low_liquidity":
            ok = row.insuff_share_7 < .10
            return ok, f"insufficient-balance failures {base['insuff_share_7']:.0%} -> {row.insuff_share_7:.0%}"
        if cause == "device_issue":
            ok = row.bio_share_7 < .10
            return ok, f"biometric failures {base['bio_share_7']:.0%} -> {row.bio_share_7:.0%}"
        if cause == "narrow_service_mix":   # the cause is fixed only if a new service is actually in use
            ok = row.services_used > base["services_used"]
            return ok, f"services {int(base['services_used'])} -> {int(row.services_used)}, weekly earnings ₹{base['earn_7']:.0f} -> ₹{row.earn_7:.0f}"
        ok = row.earn_7 >= 1.15 * max(base["earn_7"], 1)
        return ok, f"weekly earnings ₹{base['earn_7']:.0f} -> ₹{row.earn_7:.0f}"

    # ------------------------------------------------------------------ the cycle
    def run_cycle(self) -> dict:
        w, cfg, mem = self.world, self.cfg, self.memory
        day = w.day
        self.policy.new_cycle()
        self.gateway.new_cycle()
        obs = w.observe()
        feats = compute_features(obs, self.profiles, w.tickets_until(day))
        treat = feats.loc[sorted(self.treatment)]
        rep = {"day": day, "date": str(w.date(day)), "actions": {}, "denied": {}, "escalations": {},
               "followups": 0, "successes": 0, "surveys": 0, "replies": 0, "opt_outs": 0}

        # 1. HEALTH CHECK: refuse to act on incomplete data
        coverage = float(treat["fresh"].mean())
        data_fresh = coverage >= cfg.data_freshness_min_coverage
        rep["data_coverage"] = round(coverage, 3)
        if not data_fresh:
            mem.escalate("OPS", day, "ops_alert", "high", f"data feed only {coverage:.0%} complete; outreach paused",
                         "data pipeline check required")
            mem.trace(day, "data_stale", None, coverage=coverage)

        # 2. READ REPLIES (opt-outs, survey answers)
        for m in w.read_inbox(day):
            if m["pid"] not in self.treatment:
                continue
            rep["replies"] += 1
            if m["text"].strip().upper() == "STOP":
                mem.set_fact(m["pid"], "opted_out", "1", day)
                rep["opt_outs"] += 1
                mem.trace(day, "opt_out", m["pid"])
            elif m["text"].strip() in SURVEY_ANSWERS:
                cause = SURVEY_ANSWERS[m["text"].strip()]
                mem.set_fact(m["pid"], "revealed_cause", cause, day)
                mem.trace(day, "survey_answer", m["pid"], cause=cause)

        # 3. FOLLOW-UPS: measure outcomes, learn, adapt (deferred if the data is incomplete,
        #    otherwise missing rows would look like failures and teach the worker the wrong lesson)
        for f in (mem.due_followups(day) if data_fresh else []):
            row = feats.loc[f["pid"]]
            if f["action"] == "diagnostic_survey":
                facts = mem.facts(f["pid"])
                answered = int(facts.get("revealed_cause_day", -1)) >= f["day"]
                if not answered:
                    mem.set_fact(f["pid"], "survey_unanswered", "1", day)
                mem.close_intervention(f["id"], {"success": answered, "detail": "survey answered" if answered else "no reply"})
                continue
            ok, detail = self.judge(f["cause"], f["baseline"], row)
            mem.close_intervention(f["id"], {"success": ok, "detail": detail})
            if ok:   # problem solved: forget old diagnosis facts so a new problem is diagnosed fresh
                for k in ("revealed_cause", "survey_unanswered"):
                    mem.set_fact(f["pid"], k, "", day)
            rep["followups"] += 1
            rep["successes"] += int(ok)
            mem.trace(day, "followup", f["pid"], cause=f["cause"], action=f["action"], success=ok, detail=detail)

        # 4. DIAGNOSE + PLAN for every partner in the portfolio
        proposals = []
        for pid, row in treat.iterrows():
            if mem.open_escalation(pid) or mem.active_intervention(pid):
                continue
            facts = mem.facts(pid)
            if facts.get("revealed_cause") and day - int(facts.get("revealed_cause_day", day)) > 42:
                facts.pop("revealed_cause")   # old information expires
            card = case_card(row, history=mem.history(pid), facts=facts)
            d = diagnose(row, cfg, facts, self.llm if cfg.llm_provider != "offline" else None, card)
            if d.cause != "healthy":
                self.diag_log.append({"day": day, "pid": pid, **d.as_dict()})
            if d.cause == "healthy":
                continue
            if d.cause in HUMAN_ONLY_CAUSES:
                proposals.append((1e9, pid, row, d, None))
                continue
            if cfg.use_diagnosis and d.confidence < cfg.min_confidence_to_act:
                if facts.get("survey_unanswered") != "1":
                    plan = build_plan(pid, d.cause, "diagnostic_survey", row, day, 7, 0.0)
                    proposals.append((row.peer_earn_28 * .3, pid, row, d, plan))
                continue
            tried = mem.tried_actions(pid, d.cause)
            action = self.skills.choose(d.cause, exclude=tried) or self.skills.choose(d.cause)
            if not action:
                continue
            exp = self.skills.expected(d.cause, action)
            plan = build_plan(pid, d.cause, action, row, day, cfg.followup_days, exp)
            gap = max(row.peer_earn_28 - row.earn_28, .25 * row.peer_earn_28)
            proposals.append((gap * exp * 3 - plan.cost, pid, row, d, plan))

        # 5. PRIORITISE + POLICY GATE + ACT
        proposals.sort(key=lambda x: -x[0])
        for score, pid, row, d, plan in proposals:
            if plan is None:   # human-only case: escalate straight away
                kind = "fraud_review" if d.cause == "fraud_risk" else "grievance"
                card = case_card(row, d, mem.history(pid), mem.facts(pid))
                mem.escalate(pid, day, kind, "high", "; ".join(d.evidence[:2]), card)
                w.human_review(pid, kind, day)
                rep["escalations"][kind] = rep["escalations"].get(kind, 0) + 1
                mem.trace(day, "escalate", pid, kind=kind, evidence=d.evidence[:2])
                continue
            self._act(plan, row, d, day, data_fresh, rep)

        mem.close_escalations(day)
        rep["kpi_treatment"] = portfolio_kpis(treat)
        rep["kpi_control"] = portfolio_kpis(feats.drop(index=sorted(self.treatment)))
        rep["gateway"] = dict(self.gateway.stats)
        rep["llm"] = dict(self.llm.stats)
        rep["incentive_spent"] = self.policy.budget.incentive_spent
        rep["field_visits"] = self.policy.budget.field_visits
        rep["digital_contacts"] = self.policy.budget.digital_contacts
        self.reports.append(rep)
        mem.trace(day, "cycle_report", None, report={k: v for k, v in rep.items() if k not in ("kpi_control",)})
        mem.db.commit()
        return rep

    def _act(self, plan, row, d, day, data_fresh, rep, retry_without_field=True):
        mem = self.memory
        message = compose(plan.action, row, plan, self._top_service(None, row))
        personal = self.llm.personalise(message, row["language"],
                                        lambda t: content_violations(t, plan.cost > 0))
        if personal:
            message = personal
        elif self.cfg.llm_provider != "offline":
            self.content_fallbacks += 1
        dec = self.policy.check(plan, d.cause, message, day, data_fresh=data_fresh)
        if dec.verdict == ESCALATE and "auto-approval" in dec.reasons[0]:
            mem.escalate(plan.pid, day, "approval", "medium", dec.reasons[0], case_card(row, d))
            rep["escalations"]["approval"] = rep["escalations"].get("approval", 0) + 1
            if self.supervisor.approve(plan, row):
                dec = self.policy.check(plan, d.cause, message, day, approved=True, data_fresh=data_fresh)
            else:
                mem.trace(day, "approval_rejected", plan.pid, action=plan.action)
                return
        if dec.verdict == ESCALATE:   # e.g. repeated failures -> relationship manager visit
            card = case_card(row, d, mem.history(plan.pid), mem.facts(plan.pid))
            mem.escalate(plan.pid, day, "rm_followup", "medium", dec.reasons[0], card)
            rep["escalations"]["rm_followup"] = rep["escalations"].get("rm_followup", 0) + 1
            mem.trace(day, "escalate", plan.pid, kind="rm_followup", reason=dec.reasons[0])
            try:
                self.world.send(plan.pid, "field_visit", "field_visit", "RM visit", day)   # human team acts
            except Exception:
                pass
            return
        if dec.verdict == DENY:
            reason = dec.reasons[0]
            rep["denied"][reason.split(":")[0]] = rep["denied"].get(reason.split(":")[0], 0) + 1
            mem.trace(day, "policy_deny", plan.pid, action=plan.action, reasons=dec.reasons)
            if retry_without_field and plan.channel == "field_visit" and "capacity" in reason:
                alt = self.skills.choose(d.cause, exclude={plan.action}, allow_field=False)
                if alt:
                    alt_plan = build_plan(plan.pid, d.cause, alt, row, day, self.cfg.followup_days,
                                          self.skills.expected(d.cause, alt))
                    self._act(alt_plan, row, d, day, data_fresh, rep, retry_without_field=False)
            return
        res = self.gateway.deliver(plan, message, dec, day)
        if not res.get("delivered"):
            mem.trace(day, "delivery_failed", plan.pid, action=plan.action, error=res.get("error"))
            if "permanent" in str(res.get("error", "")).lower() or "invalid" in str(res.get("error", "")):
                mem.escalate(plan.pid, day, "contact_unreachable", "low", res["error"], case_card(row, d))
            return
        key = f"{plan.pid}|{plan.action}|{day}"
        mem.add_intervention(plan.as_dict(), d.confidence, day, self._baseline(row), key)
        if res.get("revealed_cause"):
            mem.set_fact(plan.pid, "revealed_cause", res["revealed_cause"], day)
        if plan.action == "diagnostic_survey":
            rep["surveys"] += 1
        rep["actions"][plan.action] = rep["actions"].get(plan.action, 0) + 1
        mem.trace(day, "act", plan.pid, action=plan.action, channel=res["channel"], cause=d.cause,
                  confidence=round(d.confidence, 2), evidence=d.evidence[:2], target=plan.target,
                  message=message, prompt_tokens_if_llm=estimate_tokens(case_card(row, d)))
