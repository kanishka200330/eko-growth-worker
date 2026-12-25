"""Outreach message templates (English and Hinglish) and the content-safety checker."""
from __future__ import annotations

import re

EN = {
    "diagnostic_survey": "Namaste {first}! Your earnings changed recently. What is the main reason? Reply 1 low wallet balance, "
                         "2 device/fingerprint problem, 3 fewer customers, 4 shop closed/break, 5 want new services, 6 complaint.",
    "liquidity_guidance": "Namaste {first}! {fail_pct} of your recent transfers/bill payments failed due to low wallet balance. "
                          "Top up instantly from the app before 10am, when most customers come.",
    "credit_line_referral": "Namaste {first}! Low wallet balance stopped {fail_pct} of your recent transactions. You may be "
                            "eligible for a float credit line - reply YES and our team will check.",
    "device_troubleshoot": "Namaste {first}! {bio_pct} of fingerprint withdrawals failed this fortnight. We will call you for a "
                           "2-minute device check (clean scanner, update RD service).",
    "device_replacement": "Namaste {first}! Your fingerprint device keeps failing. A replacement device has been approved and our "
                          "field team will contact you.",
    "cross_sell_training": "Namaste {first}! Shops near you earn extra from {service}. Watch this 2-minute video and do a test "
                           "transaction - most partners start earning from it the same week.",
    "commission_booster": "Namaste {first}! For the next 14 days you get extra commission on every transaction under an approved booster offer. "
                          "Target: {target}.",
    "reactivation_call": "Namaste {first}! We missed your transactions for {days} days. We will call you to help you restart.",
    "onboarding_kit": "Namaste {first}! Welcome! Here are 3 steps to do your first transaction today. Our team can do a test "
                      "transaction with you.",
    "recognition_message": "Well done {first}! Your earnings grew. Next milestone: {target}.",
    "field_visit": "Namaste {first}! Our field officer will visit your shop this week to help you grow.",
}
HINGLISH = {
    "diagnostic_survey": "Namaste {first} ji! Aapki kamai mein badlav aaya hai. Mukhya karan kya hai? Reply karein: 1 wallet balance kam, "
                         "2 device/fingerprint dikkat, 3 grahak kam, 4 dukaan band, 5 nayi services chahiye, 6 shikayat.",
    "liquidity_guidance": "Namaste {first} ji! Aapke {fail_pct} transfer/bill payment wallet balance kam hone se fail hue. "
                          "Subah 10 baje se pehle app se turant top-up karein.",
    "reactivation_call": "Namaste {first} ji! {days} din se aapka koi transaction nahi hua. Hum aapko call karke dobara shuru "
                         "karne mein madad karenge.",
    "cross_sell_training": "Namaste {first} ji! Aapke paas ki dukaanein {service} se extra kama rahi hain. 2 minute ka video dekhein "
                           "aur test transaction karein.",
}
OPT_OUT = " Reply STOP to opt out."
SERVICE_LABEL = {"aeps_cash_withdrawal": "Aadhaar cash withdrawal", "money_transfer": "money transfer",
                 "bill_payment": "bill payments", "recharge": "mobile recharge", "loan_collection": "loan EMI collection"}

FORBIDDEN = [r"\botp\b", r"\bpin\b", r"password", r"aadhaar number", r"bank account number", r"\bcvv\b"]


def compose(action: str, row, plan, top_service: str = "bill_payment") -> str:
    lang = row["language"]
    tpl = (HINGLISH if lang == "Hindi" else EN).get(action) or EN[action]
    first = str(row["name"]).split()[0]
    text = tpl.format(first=first, fail_pct=f"{row.insuff_share:.0%}", bio_pct=f"{row.bio_share:.0%}",
                      service=SERVICE_LABEL.get(top_service, top_service), target=plan.target,
                      days=int(min(row.days_since_last_txn, 999)))
    return text + OPT_OUT


def content_violations(text: str, approved_incentive: bool) -> list[str]:
    """Return the list of problems; empty list = safe to send."""
    v = []
    low = text.lower()
    for pat in FORBIDDEN:
        if re.search(pat, low):
            v.append(f"asks for or mentions sensitive credential ({pat})")
    promise = r"\b(get|receive|win|bonus|reward|cashback|free|extra)\W+(?:\w+\W+){0,4}(₹|rs\.?|inr)\s?\d"
    if re.search(promise, low) and not approved_incentive:
        v.append("promises money without an approved incentive")
    if "reply stop" not in low:
        v.append("missing opt-out instruction")
    if len(text) > 600:
        v.append("too long for a WhatsApp/SMS nudge")
    return v
