"""Pure helpers for routing delivery-invoice rows to Shopify stores."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional


RULE_TYPES = {"code_prefix", "invoice_client"}
MERCHANT_STORES = {"7": "irrakids", "9": "irranova"}
DRIVER_INVOICE_COMPANY = "Sendo Driver"
# Far wider than any delivery takes, far narrower than the year or more between
# two of our stores using the same order number.
DRIVER_ORDER_WINDOW_DAYS = 60


def normalize_match_value(value: Any) -> str:
    raw = str(value or "").strip().lower()
    raw = raw.replace("Ã©", "e").replace("Ã¨", "e").replace("Ãª", "e")
    raw = "".join(
        char
        for char in unicodedata.normalize("NFKD", raw)
        if not unicodedata.combining(char)
    )
    return re.sub(r"[^a-z0-9]+", " ", raw).strip()


def merchant_code_prefix(send_code: Any) -> str:
    raw = str(send_code or "").strip().lstrip("#")
    if "-" not in raw:
        return ""
    return normalize_match_value(raw.split("-", 1)[0])


def sanitize_rules(rules: Iterable[Any]) -> List[Dict[str, str]]:
    cleaned: List[Dict[str, str]] = []
    seen = set()
    for item in rules or []:
        if not isinstance(item, dict):
            continue
        match_type = str(item.get("match_type") or "").strip().lower()
        value = str(item.get("value") or "").strip()
        store = str(item.get("store") or "").strip().lower()
        carrier = str(item.get("carrier") or "").strip()
        normalized_value = normalize_match_value(value)
        normalized_carrier = normalize_match_value(carrier)
        if match_type not in RULE_TYPES or not normalized_value or not store:
            continue
        dedupe_key = (match_type, normalized_value, store, normalized_carrier)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        cleaned.append(
            {
                "match_type": match_type,
                "value": value,
                "store": store,
                "carrier": carrier,
            }
        )
    return cleaned


def resolve_row_store(
    *,
    company: Any,
    invoice_client: Any,
    send_code: Any,
    rules: Iterable[Any],
    known_stores: Iterable[str],
) -> Dict[str, Any]:
    """Route by shipment merchant identity, never by the invoice account name."""
    company_key = normalize_match_value(company)
    prefix_key = merchant_code_prefix(send_code)
    if prefix_key in MERCHANT_STORES:
        return {"store": MERCHANT_STORES[prefix_key], "source": "merchant_prefix", "rule": None}
    if not prefix_key and company_key == normalize_match_value(DRIVER_INVOICE_COMPANY):
        # Our driver invoices print the bare order name. The store is settled
        # per order by choose_driver_order, from what else the row says.
        return {"store": None, "source": "driver_invoice", "rule": None}
    if not prefix_key:
        return {"store": None, "source": "missing_prefix",
                "error": "Order reference has no merchant prefix; store identity requires review"}

    candidates: List[Dict[str, Any]] = []
    for rule in sanitize_rules(rules):
        if rule["match_type"] != "code_prefix":
            continue
        carrier_key = normalize_match_value(rule.get("carrier"))
        if carrier_key and carrier_key != company_key:
            continue
        value_key = normalize_match_value(rule.get("value"))
        if prefix_key != value_key:
            continue
        candidates.append(
            {
                "store": rule["store"],
                "source": rule["match_type"],
                "rule": rule,
                "specificity": 1 if carrier_key else 0,
            }
        )

    if candidates:
        candidates.sort(key=lambda item: item["specificity"], reverse=True)
        best_specificity = candidates[0]["specificity"]
        best = [item for item in candidates if item["specificity"] == best_specificity]
        stores_found = {item["store"] for item in best}
        if len(stores_found) == 1:
            return best[0]
        return {
            "store": None,
            "source": "conflicting_rules",
            "error": "Multiple merchant-routing rules match this invoice row",
            "candidate_stores": sorted(stores_found),
        }

    return {"store": None, "source": "unmapped_prefix",
            "error": f"Merchant prefix {prefix_key} has no store mapping; add a code-prefix rule in Merchant & store settings"}


def choose_shopify_candidate(
    candidates: Iterable[Dict[str, Any]],
    *,
    invoice_crbt: Optional[float],
    is_refused: bool = False,
    tolerance: float = 3.0,
) -> Dict[str, Any]:
    matches = [dict(item) for item in candidates or [] if isinstance(item, dict)]
    if not matches:
        return {"found": False, "error": "Order not found in any connected Shopify store"}
    if len(matches) == 1:
        return {**matches[0], "found": True, "routing_source": "unique_store_match"}

    amount_matches: List[Dict[str, Any]] = []
    if invoice_crbt is not None and not is_refused:
        for item in matches:
            try:
                if abs(float(item.get("total_price") or 0) - float(invoice_crbt)) < float(tolerance):
                    amount_matches.append(item)
            except (TypeError, ValueError):
                continue
    if len(amount_matches) == 1:
        return {**amount_matches[0], "found": True, "routing_source": "unique_amount_match"}

    return {
        "found": False,
        "ambiguous": True,
        "error": "Order number exists in multiple Shopify stores; add a merchant-routing rule",
        "candidate_stores": sorted({str(item.get("store") or "") for item in matches if item.get("store")}),
        "candidates": matches,
    }


def _as_date(value: Any) -> Optional[dt.date]:
    try:
        return dt.date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


def _same_customer(left: Any, right: Any) -> bool:
    a, b = ("".join(char for char in unicodedata.normalize("NFKD", str(value or "")).casefold() if char.isalnum())
            for value in (left, right))
    if not a or not b:
        return False
    return a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a))


def choose_driver_order(
    candidates: Iterable[Dict[str, Any]],
    *,
    invoice_crbt: Optional[float],
    customer_name: Any,
    delivery_date: Any,
    tolerance: float = 3.0,
) -> Dict[str, Any]:
    """Pick the one Shopify order a driver-invoice row can be about.

    Each store numbers its own orders, so the number alone regularly names two
    orders: this month's Irranova order and a year-old Irrakids one for somebody
    else. An order qualifies when it was placed around the delivery and either
    its customer or its amount agrees with the row. Payment cannot be undone
    from here, so anything short of that is left for a person to review.
    """
    matches = [dict(item) for item in candidates or [] if isinstance(item, dict)]
    if not matches:
        return {"found": False, "error": "Order not found in any connected Shopify store"}
    delivered = _as_date(delivery_date)
    if delivered is None:
        return {"found": False, "error": "Driver invoice row has no date to check the order against"}

    def describe(item: Dict[str, Any]) -> str:
        return f"{item.get('store')} order of {_as_date(item.get('created_at')) or 'unknown date'}"

    recent = []
    for item in matches:
        created = _as_date(item.get("created_at"))
        if created and abs((delivered - created).days) <= DRIVER_ORDER_WINDOW_DAYS:
            recent.append(item)
    if not recent:
        return {"found": False, "error": "Only an unrelated older order has this number: "
                + ", ".join(describe(item) for item in matches)}
    active = [item for item in recent if not item.get("cancelled_at")]
    if not active:
        return {"found": False, "error": "Order is cancelled in Shopify: "
                + ", ".join(describe(item) for item in recent)}

    scored = []
    for item in active:
        evidence = ["order date"]
        if _same_customer(customer_name, item.get("customer_name")):
            evidence.append("customer name")
        try:
            if invoice_crbt is not None and abs(float(item.get("total_price") or 0) - float(invoice_crbt)) < tolerance:
                evidence.append("amount")
        except (TypeError, ValueError):
            pass
        if len(evidence) > 1:
            scored.append((("customer name" in evidence, "amount" in evidence), evidence, item))
    if not scored:
        return {"found": False, "error": "Neither customer nor amount matches the "
                + ", ".join(describe(item) for item in active)}
    best = max(rank for rank, _, _ in scored)
    winners = [(evidence, item) for rank, evidence, item in scored if rank == best]
    if len(winners) > 1:
        return {"found": False, "ambiguous": True,
                "error": "Order number matches this delivery in more than one Shopify store",
                "candidate_stores": sorted({str(item.get("store") or "") for _, item in winners})}
    evidence, item = winners[0]
    return {**item, "found": True, "routing_source": "driver_order_identity", "identity_evidence": evidence}
