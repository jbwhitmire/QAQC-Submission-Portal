"""The rules engine — evaluates a RuleDef against extracted field values.

Supports the NETA/IEEE check shapes from the project plan:
  present | format | threshold | deviation | phase_balance | lookup_table
Each returns a RuleResult (passed/failed + human detail).  A rule targeting a
field that is ABSENT fails as "missing" for presence, and is reported as
"cannot evaluate (value missing)" for numeric rules -- a blank submittal should
not silently pass a range check.
"""
from __future__ import annotations

import re
from typing import Optional

from .models import FieldValue, RuleDef, RuleResult, RuleType

_OPS = {
    ">=": lambda a, b: a >= b,
    ">": lambda a, b: a > b,
    "<=": lambda a, b: a <= b,
    "<": lambda a, b: a < b,
    "==": lambda a, b: a == b,
}


def _result(rule: RuleDef, passed: bool, detail: str,
            field: Optional[str], value_found: Optional[str]) -> RuleResult:
    return RuleResult(
        rule=rule.name, type=rule.type, severity=rule.severity, passed=passed,
        field=field, value_found=value_found, detail=detail, placeholder=rule.placeholder,
    )


def evaluate_rule(rule: RuleDef, fields: dict[str, FieldValue]) -> RuleResult:
    if rule.type == RuleType.PRESENT:
        fv = fields.get(rule.field or "")
        present = bool(fv and fv.present)
        return _result(rule, present,
                       "present" if present else (rule.message or "required value is missing"),
                       rule.field, fv.raw if fv else None)

    if rule.type == RuleType.FORMAT:
        fv = fields.get(rule.field or "")
        raw = fv.raw if fv else None
        if not raw:
            return _result(rule, False, rule.message or "missing (cannot check format)",
                           rule.field, raw)
        ok = bool(re.fullmatch(rule.pattern or ".*", raw.strip()))
        return _result(rule, ok,
                       "format ok" if ok else (rule.message or f"'{raw}' does not match {rule.pattern}"),
                       rule.field, raw)

    if rule.type == RuleType.THRESHOLD:
        fv = fields.get(rule.field or "")
        val = fv.value if fv else None
        if val is None:
            return _result(rule, False, "value missing (cannot evaluate threshold)",
                           rule.field, fv.raw if fv else None)
        op = _OPS.get(rule.op or ">=")
        ok = op(val, rule.limit)
        return _result(rule, ok,
                       f"{val} {rule.op} {rule.limit}" if ok
                       else (rule.message or f"{val} fails {rule.op} {rule.limit}"),
                       rule.field, fv.raw)

    if rule.type == RuleType.DEVIATION:
        fv = fields.get(rule.field or "")
        val = fv.value if fv else None
        nominal = rule.nominal
        if nominal is None and rule.nominal_field:
            nf = fields.get(rule.nominal_field)
            nominal = nf.value if nf else None
        if val is None or nominal in (None, 0):
            return _result(rule, False, "value or nominal missing (cannot evaluate deviation)",
                           rule.field, fv.raw if fv else None)
        dev = abs(val - nominal) / abs(nominal) * 100.0
        ok = dev <= (rule.tolerance_pct or 0)
        return _result(rule, ok,
                       f"deviation {dev:.2f}% (nominal {nominal})"
                       + ("" if ok else f" exceeds {rule.tolerance_pct}%"),
                       rule.field, fv.raw)

    if rule.type == RuleType.PHASE_BALANCE:
        vals = []
        for f in (rule.fields or []):
            fv = fields.get(f)
            if fv and fv.value is not None:
                vals.append(fv.value)
        if len(vals) < 2:
            return _result(rule, False, "need >=2 phase values (cannot evaluate balance)",
                           ",".join(rule.fields or []), None)
        mean = sum(vals) / len(vals)
        spread = (max(vals) - min(vals)) / mean * 100.0 if mean else 0.0
        ok = spread <= (rule.tolerance_pct or 0)
        return _result(rule, ok,
                       f"phase spread {spread:.2f}%"
                       + ("" if ok else f" exceeds {rule.tolerance_pct}%"),
                       ",".join(rule.fields or []), ", ".join(str(v) for v in vals))

    if rule.type == RuleType.LOOKUP_TABLE:
        fv = fields.get(rule.field or "")
        val = fv.value if fv else None
        keyf = fields.get(rule.key_field or "")
        key = keyf.raw if keyf else None
        if val is None or not key:
            return _result(rule, False, "value or key missing (cannot evaluate lookup)",
                           rule.field, fv.raw if fv else None)
        minimum = (rule.table or {}).get(key)
        if minimum is None:
            return _result(rule, False, f"no table entry for key '{key}'", rule.field, fv.raw)
        ok = val >= minimum
        return _result(rule, ok,
                       f"{val} >= min {minimum} for '{key}'" if ok
                       else f"{val} below min {minimum} for '{key}'",
                       rule.field, fv.raw)

    return _result(rule, False, f"unknown rule type {rule.type}", rule.field, None)
