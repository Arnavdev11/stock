"""Validation helpers for the separate StockLens Growth Events workflow.

This module intentionally does not modify the existing 14-category news schema,
vault format, publication signatures, Publisher, or production data.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from urllib.parse import urlsplit

EVENT_TYPES = {
    "order": "Orders / Contracts",
    "order_book": "Order Book",
    "capex": "Capex",
    "capacity": "Capacity Expansion",
    "acquisition": "Acquisitions / JVs",
    "business": "New Businesses",
}
MEASURES_BY_TYPE = {
    "order": {"order_announced", "order_inflow", "deal_value_tcv"},
    "order_book": {"order_book"},
    "capex": {"capex_actual", "capex_approved", "capex_planned"},
    "capacity": {"capacity_planned", "capacity_operational"},
    "acquisition": {None},
    "business": {None},
}
STATUSES_BY_MEASURE = {
    "order_announced": {None, "announced"},
    "order_inflow": {None},
    "deal_value_tcv": {None},
    "order_book": {None},
    "capex_actual": {None, "completed"},
    "capex_approved": {None, "approved"},
    "capex_planned": {None, "planned"},
    "capacity_operational": {None, "completed"},
    "capacity_planned": {None, "planned", "approved", "announced"},
}
REQUIRED = {
    "symbol", "date", "event_type", "title", "description", "value",
    "currency", "unit", "measure", "segment", "status", "source_name",
    "source_url", "source_date", "retrieved_on", "evidence_quote",
}
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&-]{0,19}$")
URL_RE = re.compile(r"^https://[^\s/]+(?:/[^\s]*)?$", re.I)


def _date(value):
    if not isinstance(value, str):
        return False
    try:
        dt.date.fromisoformat(value)
        return len(value) == 10
    except ValueError:
        return False


def validate_growth_event(event):
    """Return a list of actionable validation errors; never mutate the input."""
    if not isinstance(event, dict):
        return ["event must be an object"]
    errors = []
    missing = REQUIRED - set(event)
    extra = set(event) - REQUIRED
    if missing:
        errors.append("missing fields: " + ", ".join(sorted(missing)))
    if extra:
        errors.append("unexpected fields: " + ", ".join(sorted(extra)))
    if missing:
        return errors

    if not isinstance(event["symbol"], str) or not SYMBOL_RE.fullmatch(event["symbol"]):
        errors.append("symbol must be an uppercase exchange ticker")
    if not _date(event["date"]) or not _date(event["retrieved_on"]):
        errors.append("date and retrieved_on must be YYYY-MM-DD")
    if event["source_date"] is not None and not _date(event["source_date"]):
        errors.append("source_date must be null or YYYY-MM-DD")
    kind = event["event_type"]
    if not isinstance(kind, str) or kind not in EVENT_TYPES:
        errors.append("event_type is not one of the six Growth Events types")
    measure = event["measure"]
    if measure is not None and not isinstance(measure, str):
        errors.append("measure must be null or text")
    elif isinstance(kind, str) and kind in MEASURES_BY_TYPE and measure not in MEASURES_BY_TYPE[kind]:
        errors.append("measure is not permitted for this event_type")
    if measure is not None and isinstance(measure, str) and measure not in STATUSES_BY_MEASURE:
        errors.append("measure is unknown")
    status = event["status"]
    if status is not None and not isinstance(status, str):
        errors.append("status must be null or text")
    elif isinstance(measure, str) and measure in STATUSES_BY_MEASURE and status not in STATUSES_BY_MEASURE[measure]:
        errors.append("status is not permitted for this measure")
    if isinstance(status, str) and status not in {"announced", "planned", "approved", "completed"}:
        errors.append("status is not recognised")
    for field in ("title", "description", "source_name", "evidence_quote"):
        if not isinstance(event[field], str) or not event[field].strip():
            errors.append(field + " must be non-empty text")
    source_url = event["source_url"]
    try:
        parsed_url = urlsplit(source_url) if isinstance(source_url, str) else None
        valid_url = bool(
            parsed_url
            and parsed_url.scheme.lower() == "https"
            and parsed_url.hostname
            and not parsed_url.username
            and not parsed_url.password
            and not any(ch.isspace() for ch in source_url)
        )
        if parsed_url:
            parsed_url.port  # force validation of malformed ports
    except ValueError:
        valid_url = False
    if not valid_url:
        errors.append("source_url must be a valid HTTPS URL without credentials")
    if event["segment"] is not None and not isinstance(event["segment"], str):
        errors.append("segment must be null or text")
    value = event["value"]
    if value is None:
        if event["currency"] is not None or event["unit"] is not None:
            errors.append("currency and unit must be null when value is null")
    else:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            errors.append("value must be null or a positive finite number")
        if not isinstance(event["currency"], str) or not event["currency"].strip():
            errors.append("currency is required when value is present")
        if not isinstance(event["unit"], str) or not event["unit"].strip():
            errors.append("unit is required when value is present")
    return errors


def growth_event_category(event_type):
    """Map the website's stable event_type key to its display label."""
    try:
        return EVENT_TYPES[event_type]
    except KeyError:
        raise ValueError("unknown Growth Events event_type")
