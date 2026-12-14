"""Deterministic Schengen short-stay calculation (no database, no UI). See docs/SCHENGEN.md."""
from .engine import ENGINE_VERSION, LIMIT, RULE_FROM, WINDOW, DayInfo, Ledger, Stay

__all__ = ["ENGINE_VERSION", "LIMIT", "RULE_FROM", "WINDOW", "DayInfo", "Ledger", "Stay"]
