"""
CHANNEL GATEWAY: the only door from the worker to the outside world.

Handles real-world failure modes:
  * refuses anything without a valid policy token
  * retries transient errors with exponential backoff (simulated, no real sleep)
  * circuit breaker per channel: after N consecutive failures it stops calling the
    channel for the rest of the cycle and fails fast
  * fallback channel chain: WhatsApp -> SMS -> IVR call
  * permanent errors (invalid number, no WhatsApp) are remembered so they are not retried
  * a dead-letter list keeps anything that could not be delivered, for human follow-up
(Multi-channel delivery through one gateway is the idea behind OpenClaw's messaging gateway.)
"""
from __future__ import annotations

from .errors import (ChannelOutage, CircuitOpenError, PermanentChannelError,
                     TransientChannelError)

FALLBACK = {"whatsapp": ["whatsapp", "sms", "ivr_call"], "sms": ["sms", "ivr_call"],
            "ivr_call": ["ivr_call", "sms"], "field_visit": ["field_visit"]}


class CircuitBreaker:
    def __init__(self, threshold: int = 5):
        self.threshold, self.failures, self.open = threshold, 0, False

    def record(self, ok: bool):
        if ok:
            self.failures, self.open = 0, False
        else:
            self.failures += 1
            if self.failures >= self.threshold:
                self.open = True


class Gateway:
    def __init__(self, world, memory, policy, max_retries: int = 3):
        self.world, self.memory, self.policy = world, memory, policy
        self.max_retries = max_retries
        self.breakers: dict[str, CircuitBreaker] = {}
        self.dead_letters: list[dict] = []
        self.stats = {"sent": 0, "retries": 0, "fallbacks": 0, "permanent_failures": 0,
                      "circuit_open_skips": 0, "dead_letters": 0, "backoff_seconds_simulated": 0.0,
                      "rejected_unsigned": 0}

    def new_cycle(self):
        for b in self.breakers.values():   # half-open: try again next cycle
            b.open, b.failures = False, 0

    def deliver(self, plan, message: str, decision, day: int) -> dict:
        if not decision.allowed or not self.policy.verify(decision.token, plan.pid, plan.action, day):
            self.stats["rejected_unsigned"] += 1
            raise PermissionError("gateway refused: no valid policy decision")
        bad = set((self.memory.facts(plan.pid).get("bad_channel") or "").split(",")) - {""}
        chain = [c for c in FALLBACK[plan.channel] if c not in bad]
        last_err = None
        for i, ch in enumerate(chain):
            if i > 0:
                self.stats["fallbacks"] += 1
            br = self.breakers.setdefault(ch, CircuitBreaker())
            if br.open:
                self.stats["circuit_open_skips"] += 1
                last_err = CircuitOpenError(f"{ch} circuit open")
                continue
            for attempt in range(self.max_retries):
                try:
                    res = self.world.send(plan.pid, ch, plan.action, message, day, plan.cost)
                    br.record(True)
                    self.stats["sent"] += 1
                    self.memory.log_message(plan.pid, day, ch, plan.action, True)
                    return {**res, "channel": ch, "attempts": attempt + 1}
                except PermanentChannelError as e:
                    self.stats["permanent_failures"] += 1
                    bad.add(ch)
                    self.memory.set_fact(plan.pid, "bad_channel", ",".join(sorted(bad)), day)
                    last_err = e
                    break
                except TransientChannelError as e:
                    br.record(False)
                    last_err = e
                    self.stats["retries"] += 1
                    self.stats["backoff_seconds_simulated"] += 2 ** attempt
                    if br.open or isinstance(e, ChannelOutage) and attempt >= 1:
                        break
        self.memory.log_message(plan.pid, day, plan.channel, plan.action, False)
        self.stats["dead_letters"] += 1
        self.dead_letters.append({"pid": plan.pid, "day": day, "action": plan.action, "error": repr(last_err)})
        return {"delivered": False, "error": repr(last_err)}
