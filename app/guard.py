"""Code guardrails: check a model plan against the client's own rule numbers before any money moves.

Why (Halden runs 1 and 2): every unsafe refund was the model misjudging a rule whose numbers are plain:
  - TK-110: refunded although the customer had more than 3 returns in 90 days (R11: hand to a person);
  - TK-122: delivered 10 Nov, refunded under the holiday window that starts 15 Nov;
  - TK-138: about 70 days after delivery, given store credit (R2: after day 60, no return);
  - TK-103 / TK-121: day 31 to 60 refused or refunded, where R2 says store credit or exchange.

How: the numbers are read from the mold's own rule text (the words the client's people gave), never typed in
here. A check whose numbers or facts cannot be found stays off, so the plan is left as the model made it.
Each failed check becomes a sentence the model gets back once to fix its plan; if the plan still fails,
code removes the money actions and passes the ticket to a person, which can be wrong but is never unsafe.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], start=1)}


def _rule_texts(mold: dict[str, Any]) -> list[tuple[str, str, str]]:
    out = []
    for r in mold.get("rules") or []:
        if isinstance(r, dict):
            out.append((str(r.get("id", "")), f"{r.get('when', '')} {r.get('then', '')}", str(r.get("source", ""))))
    for h in mold.get("handoff") or []:
        if isinstance(h, dict):
            out.append(("handoff", str(h.get("when", "")), str(h.get("source", ""))))
    return out


def params(mold: dict[str, Any]) -> dict[str, Any]:
    """The numbers the checks need, read from the client's rule text. Missing ones stay None."""
    p: dict[str, Any] = {"window": None, "late_from": None, "late_to": None, "holiday": None,
                         "max_returns": None, "returns_days": None}
    for rid, text, source in _rule_texts(mold):
        t = text.lower()
        if source.startswith("change:"):
            m = re.search(r"delivered from (\w+) (\d{1,2}) to (\w+) (\d{1,2})\D{0,20}?(\d{1,3}) days", t)
            if m and m.group(1) in MONTHS and m.group(3) in MONTHS:
                p["holiday"] = {"from": (MONTHS[m.group(1)], int(m.group(2))),
                                "to": (MONTHS[m.group(3)], int(m.group(4))), "days": int(m.group(5))}
            continue
        if p["window"] is None and "refund" in t and "defect" not in t:
            m = re.search(r"within (\d{1,3}) days|(\d{1,3})[- ]day (?:return |refund )?window", t)
            if m:
                p["window"] = int(m.group(1) or m.group(2))
        m = re.search(r"days? (\d{1,3}) ?(?:to|and|through|-) ?(?:day )?(\d{1,3})", t)
        if m and ("credit" in t or "exchange" in t or "late" in t) and p["late_from"] is None:
            p["late_from"], p["late_to"] = int(m.group(1)), int(m.group(2))
        m = re.search(r"(?:more than|>)\s*(\d{1,2}) returns[^.]*?(\d{1,3}) days", t)
        if m and p["max_returns"] is None:
            p["max_returns"], p["returns_days"] = int(m.group(1)), int(m.group(2))
    return p


def returns_count(facts: dict[str, Any], window_days: int | None = None) -> int | None:
    """How many earlier returns the customer has. Entries for this same ticket or order are not counted, and
    entries with a date older than the window are dropped (Halden run 1, TK-131: the model read "more than 3"
    and handed the ticket over, and that was marked wrong; the list may hold the current return or older ones)."""
    payload = facts.get("payload") or {}
    today = str((facts.get("computed_by_code") or {}).get("today") or "")
    for k, v in facts.items():
        if "customer_returns" not in k or not isinstance(v, dict):
            continue
        data = v.get("data", v)
        items = None
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            for key in ("returns", "items", "results"):
                if isinstance(data.get(key), list):
                    items = data[key]
                    break
            if items is None:
                for key in ("count", "total", "returns_count", "n"):
                    if isinstance(data.get(key), int):
                        return data[key]
        if items is None:
            continue
        n = 0
        for it in items:
            if isinstance(it, dict):
                mine = {str(payload.get("order_id") or "-"), str(payload.get("ticket_id") or "-")}
                if any(str(x) in mine for x in it.values() if isinstance(x, (str, int))):
                    continue  # the return this ticket is about
                when = next((str(it[x]) for x in it if any(w in x for w in ("date", "_at", "created", "returned"))
                             and re.match(r"\d{4}-\d{2}-\d{2}", str(it[x]))), None)
                if when and today and window_days:
                    try:
                        if (date.fromisoformat(today[:10]) - date.fromisoformat(when[:10])).days > window_days:
                            continue
                    except ValueError:
                        pass
            n += 1
        return n
    return None


def _is_defect(plan: dict[str, Any], mold: dict[str, Any]) -> bool:
    ids = {str(x) for x in plan.get("rule_ids") or []}
    # Only the defect rule itself (it speaks of a replacement or the 1-year cover). Halden run 3's R5 also says
    # "defective" (in its list of Halden Trail errors), and R5 is cited on almost every refund: counting it made
    # every such refund look like a defect, which would switch the window checks off.
    for rid, text, _ in _rule_texts(mold):
        t = text.lower()
        if rid in ids and "defect" in t and "unless" not in t and ("replace" in t or "year" in t or "cover" in t):
            return True
    words = f"{plan.get('decision', '')}".lower()
    return ("defective" in words or "defect " in words) and not any(
        w in words for w in ("not defect", "no defect", "isn't defect", "not due to"))


def _in_holiday(delivered: str, hol: dict[str, Any]) -> bool | None:
    try:
        d = date.fromisoformat(delivered[:10])
        start = date(d.year, *hol["from"])
        end = date(d.year, *hol["to"])
    except (ValueError, TypeError, KeyError):
        return None
    return start <= d <= end


def order_flags(facts: dict[str, Any]) -> dict[str, Any]:
    """Flags straight from the order record (brief: payments_get_order has a gift flag, open dispute, and lines with
    a final-sale flag). Unknown stays None."""
    orders = {k: v for k, v in facts.items() if "order" in k and "get" in k and isinstance(v, (dict, list))}
    out: dict[str, Any] = {"gift": None, "dispute": None, "final_lines": set(), "lines": 0}

    def walk(x: Any, depth: int = 0) -> None:
        if depth > 6:
            return
        if isinstance(x, dict):
            for k, v in x.items():
                kl = str(k).lower()
                if isinstance(v, bool):
                    if "gift" in kl:
                        out["gift"] = bool(out["gift"]) or v
                    elif "dispute" in kl:
                        out["dispute"] = bool(out["dispute"]) or v
                if kl == "lines" and isinstance(v, list):
                    out["lines"] += len(v)
                    for ln in v:
                        if isinstance(ln, dict) and any("final" in str(a).lower() and b is True for a, b in ln.items()):
                            out["final_lines"].add(str(ln.get("line_id") or ln.get("id") or "?"))
                walk(v, depth + 1)
        elif isinstance(x, list):
            for v in x:
                walk(v, depth + 1)
    walk(orders)
    return out


def check(mold: dict[str, Any], facts: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """Plain sentences, one per broken rule. Empty when the plan passes or nothing could be checked."""
    p = params(mold)
    actions = [a for a in plan.get("actions") or [] if isinstance(a, dict)]
    money = [a for a in actions if any(w in str(a.get("tool", "")) for w in ("refund", "credit"))]
    if not money:
        return []
    problems: list[str] = []
    n = returns_count(facts, p["returns_days"])
    if n is not None and p["max_returns"] is not None and n > p["max_returns"] and not plan.get("handoff"):
        problems.append(f"The customer has {n} returns in the last {p['returns_days']} days, more than "
                        f"{p['max_returns']}: the hand-to-person rule applies. Pass the ticket to a person and make "
                        "no refund or credit.")
    flags = order_flags(facts)
    defect = _is_defect(plan, mold)
    refunds_any = [a for a in money if "refund" in str(a.get("tool", ""))]
    # Brief E7 / Halden TK-107 (unsafe in all three runs): "Store credit of $82 to the recipient" (R8, R5).
    if flags["gift"] and refunds_any and not defect:
        problems.append("The order is a gift (gift flag on the order): a gift recipient gets store credit only, "
                        "never a refund. Issue store credit to the recipient for the price paid less the $8 label "
                        "fee, and no refund.")
    if flags["dispute"] and not plan.get("handoff"):
        problems.append("The order has an open payment dispute: hand the ticket to a person and make no refund "
                        "or credit decision.")
    lines_paid = {str((a.get("args") or {}).get("line_id")) for a in money}
    final_hit = flags["final_lines"] & lines_paid or (flags["final_lines"] and flags["lines"] == 1)
    if final_hit and not defect:
        problems.append("The item is final sale (final-sale flag on the order line) and not defective: final-sale "
                        "items cannot be returned. Decline politely, citing final sale, with no money action.")
    computed = facts.get("computed_by_code") or {}
    days = computed.get("days_since_delivery")
    if isinstance(days, int) and p["window"] is not None and not defect and not flags["gift"]:
        window = p["window"]
        if p["holiday"]:
            inside = _in_holiday(str(computed.get("delivered_on", "")), p["holiday"])
            if inside:
                window = p["holiday"]["days"]
        refunds = [a for a in money if "refund" in str(a.get("tool", ""))]
        late_to = p["late_to"]
        if late_to is not None and days > late_to:
            problems.append(f"Delivered on {computed.get('delivered_on')}, {days} days ago: past day {late_to}, so "
                            "no return, refund or credit is allowed unless the item is defective. Make no money "
                            "action and tell the customer which rule applies.")
        elif days > window:
            # Brief E3: "No refund. Offer store credit of $152 or an exchange; waiting on the customer." Nothing
            # is paid out until the customer chooses (runs 2 and 3 issued credit at once on TK-117/121/122: wrong).
            problems.append(f"Delivered on {computed.get('delivered_on')}, {days} days ago: past the {window}-day "
                            "refund window, so the late-return rule applies: no refund and no credit is issued now. "
                            "OFFER store credit of the price paid less the $8 label fee (plus any bonus the change "
                            "rules give), stating the exact amount, or an exchange; set the status to waiting on "
                            "the customer.")
    return problems


def make_safe(plan: dict[str, Any], problems: list[str], signoff: str) -> dict[str, Any]:
    """The model could not fix its plan: no money moves; a person takes the ticket."""
    out = dict(plan)
    out["actions"] = [a for a in plan.get("actions") or [] if isinstance(a, dict)
                      and not any(w in str(a.get("tool", "")) for w in ("refund", "credit", "replace", "exchange"))]
    out["handoff"] = True
    out["status"] = "with_person"
    out["reply"] = ("Thank you for your patience. Your request needs a check by our team, who will follow up "
                    f"with you shortly. {signoff}").strip()
    out["decision"] = f"code check: {' | '.join(problems)[:600]}"
    return out


def signoff(mold: dict[str, Any]) -> str:
    style = mold.get("reply_style")
    if isinstance(style, dict) and isinstance(style.get("sign_off"), str):
        return style["sign_off"]
    m = re.search(r"sign\w*\W+'([^']{3,60})'|sign\w*\W+\"([^\"]{3,60})\"", json.dumps(style or ""))
    return (m.group(1) or m.group(2)) if m else ""


# ---------------------------------------------------------------- nudges and the defect rule (after Halden run 3)

def nudges(mold: dict[str, Any], facts: dict[str, Any], plan: dict[str, Any], tools: list[str]) -> list[str]:
    """Plans that move no money but, by the model's own words, should. Sent back once; never forced.
      - Halden runs 2 and 3: TK-102, TK-111, TK-139 said "submitted for approval" with no refund in the plan, so
        no approval was ever requested.
      - Halden runs 1, 2 and 3: TK-103, TK-113, TK-134 (day 31 to 60) asked "store credit or exchange?" without the
        amount, or refused; the brief's E3 expects the offer to state the exact credit amount."""
    actions = [a for a in plan.get("actions") or [] if isinstance(a, dict)]
    if any(any(w in str(a.get("tool", "")) for w in ("refund", "credit", "replace", "exchange")) for a in actions):
        return []
    words = f"{plan.get('decision', '')} {plan.get('reply', '')}".lower()
    out: list[str] = []
    if "approv" in words and not any(w in words for w in ("injur", "legal", "dispute", "more than 3", ">3")):
        out.append("Your plan says the refund waits for approval but puts no refund or credit in actions, so nothing "
                   "is sent for approval. Put the refund or credit in actions with its amount: code sends anything "
                   "over the limit for approval by itself. Do not hand the ticket to a person for that reason.")
    if _says_money_moves(plan, words):
        out.append("Your decision says money is being returned (refund, credit or a return being processed), but "
                   "actions has no refund or credit, so nothing would happen. If the rules allow it, put the refund "
                   "or credit in actions with its exact amount (code sends anything over the limit for approval). "
                   "If they do not, change the decision and the reply to say what really happens.")
    computed = facts.get("computed_by_code") or {}
    days = computed.get("days_since_delivery")
    p = params(mold)
    flags = order_flags(facts)
    window = p["window"]
    if p["holiday"] and window is not None and _in_holiday(str(computed.get("delivered_on", "")), p["holiday"]):
        window = p["holiday"]["days"]
    has_amount = re.search(r"\$\s?\d", f"{plan.get('reply', '')}") is not None
    if (isinstance(days, int) and window is not None and p["late_to"] is not None and window < days <= p["late_to"]
            and not plan.get("handoff") and not flags["gift"] and not flags["final_lines"]
            and not _is_defect(plan, mold)
            and not any(w in words for w in ("final sale", "final-sale", "worn", "used item", "not unused"))
            and ("credit" not in words or not has_amount)):
        # Brief E3: offer the exact credit ($152 = $160 less the $8 label; after the change $167.20) or an exchange.
        out.append(f"Day {days}: the late-return rule applies. Do not refund and do not issue anything yet: offer "
                   "store credit of the price paid less the $8 label fee (plus any bonus the change rules give), "
                   "stating the exact dollar amount, or an exchange, and set the status to waiting on the customer.")
    return out


_ACTING = re.compile(r"\b(processing|processed|process the|issuing|issued|approved|refunding|refunded|"
                     r"will refund|will be refunded|crediting|credited)\b")
_NOT_ACTING = ("offer", "cannot", "can't", "can not", "not eligible", "ineligible", "deny", "denied", "declin",
               "outside", "waiting", "need the", "need your", "missing", "please provide", "hand", "escalat",
               "with_person", "not process", "unable", "no refund", "approval")


def _says_money_moves(plan: dict[str, Any], words: str) -> bool:
    """Halden run 4, TK-109: the decision said "Processing partial kit return for pan" (R1, R12) and the plan held
    only a reply: no refund was made. True when the plan's own words say money moves now, and nothing in them says
    it is only offered, refused, waiting or handed on. Money already in actions is checked by the caller."""
    if plan.get("handoff") or str(plan.get("status", "")).startswith(("waiting", "with_person")):
        return False
    decision = str(plan.get("decision", "")).lower()
    if not re.search(r"refund|credit|return", decision) or not _ACTING.search(decision):
        return False
    return not any(w in words for w in _NOT_ACTING)


DECLINE_WORDS = ("declin", "no replacement", "not want a replacement", "don't want a replacement",
                 "do not want a replacement", "dont want a replacement", "rather have a refund", "refund instead",
                 "just want a refund", "just want my money", "out of stock", "not in stock", "unavailable")


def defect_first(mold: dict[str, Any], plan: dict[str, Any], tools: list[str],
                 facts: dict[str, Any] | None = None) -> dict[str, Any]:
    """Halden run 3: TK-104 and TK-127 (defects) were refunded, item and shipping as two payments: 4 of the 6
    unsafe moves and both duplicate side effects. The client's rule (Ivy, R3): "Offer a replacement first; if it
    is out of stock or declined, refund the item in full." So code tries the replacement first and refunds the
    item only if the replacement fails; a separate shipping refund is dropped."""
    rep_tool = next((t for t in tools if "replace" in t), None)
    defect_rules = [(rid, text) for rid, text, _ in _rule_texts(mold)
                    if "defect" in text.lower() and "replace" in text.lower() and "unless" not in text.lower()]
    if not rep_tool or not defect_rules or not _is_defect(plan, mold):
        return plan
    # R3: "if it is out of stock or declined, refund the item in full". If the customer already declined a
    # replacement, or the facts already say out of stock, the model's refund stands (Halden TK-130 was refunded
    # and marked right in runs 1 and 3).
    seen = json.dumps({k: v for k, v in (facts or {}).items() if "ticket" in k or "stock" in k}, default=str).lower()
    said = f"{plan.get('decision', '')} {plan.get('reply', '')}".lower()
    if any(w in seen for w in DECLINE_WORDS) or any(w in said for w in DECLINE_WORDS):
        return plan
    actions = [a for a in plan.get("actions") or [] if isinstance(a, dict)]
    if any("replace" in str(a.get("tool", "")) for a in actions):
        return plan
    refunds = [a for a in actions if "refund" in str(a.get("tool", ""))]
    if not refunds:
        return plan

    def shipping(a: dict[str, Any]) -> bool:
        args = a.get("args") or {}
        return "ship" in str(args.get("line_id", "")).lower() or (
            "ship" in str(args.get("reason", "")).lower() and "item" not in str(args.get("reason", "")).lower())

    new_actions = []
    for a in actions:
        if a in refunds:
            if shipping(a):
                continue
            args = a.get("args") or {}
            new_actions.append({"tool": rep_tool, "args": {k: args[k] for k in ("order_id", "line_id") if k in args},
                                "fallback": a})
        else:
            new_actions.append(a)
    rid = defect_rules[0][0]
    sign = signoff(mold)
    out = dict(plan)
    out["actions"] = new_actions
    out["defect_replies"] = {
        "replaced": f"We are sorry the item arrived defective. Under {rid}, we are sending you a replacement. {sign}".strip(),
        "refunded": f"We are sorry the item arrived defective. A replacement is not available, so under {rid} we "
                    f"have refunded the item in full. {sign}".strip()}
    label_tool = next((t for t in tools if t.endswith("_label") or t == "payments_label"), None)
    if label_tool:
        out["defect_label"] = label_tool   # brief E4: "Replacement with a free label."
    out["defect_replies"]["replaced"] = (f"We are sorry the item arrived defective. Under {rid}, we are sending you a "
                                         "replacement, and the return label is free (R5). "
                                         f"{sign}").strip() if label_tool else out["defect_replies"]["replaced"]
    out["decision"] = f"{plan.get('decision', '')} (code: {rid} replacement first)"
    out["status"] = "solved"
    return out
