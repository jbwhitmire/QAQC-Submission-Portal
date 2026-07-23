"""Schemas for test-page definitions and validation results (pydantic v2).

A *definition* (loaded from one YAML per test-page type) declares:
  - how to IDENTIFY the page (title phrases),
  - how to EXTRACT each field (by table label or coordinate anchor),
  - the RULES to check (presence/format + engineering ranges).

The *result* models are what the validator emits and the report layer consumes.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


# --------------------------------------------------------------------------- #
#  Definition side (parsed from YAML)                                          #
# --------------------------------------------------------------------------- #
class ExtractMethod(str, Enum):
    TABLE_LABEL = "table_label"      # find a table cell == label, take the neighbour
    COORD_ANCHOR = "coord_anchor"    # crop a bbox and read its text
    LINE_LABEL = "line_label"        # find the label token, read words to its right
    REGEX = "regex"                  # first capture group of a regex over page text
    TABLE_COLUMN = "table_column"    # collect a measurement column, reduce (max/min/..)
    TABLE_ROW = "table_row"          # collect a labeled row's numbers, reduce


class FieldDef(BaseModel):
    name: str
    method: ExtractMethod = ExtractMethod.TABLE_LABEL
    label: Optional[str] = None                 # for table_label / line_label
    bbox: Optional[list[float]] = None          # [x0, top, x1, bottom] for coord_anchor
    # when several values share a label row, pick the Nth neighbour (0 = first)
    occurrence: int = 0
    regex: Optional[str] = None                 # for method=regex (group 1 = value)
    table_anchor: Optional[str] = None          # table_column/table_row: phrase selecting the table
    column_header: Optional[str] = None         # table_column: header of the column(s)
    row_label: Optional[str] = None             # table_row: first-cell label of the row
    # reduce: first|max|min|mean|spread_pct_of_min
    #   spread_pct_of_min = (max-min)/min*100  -> "within X% of the lowest" checks
    reduce: str = "first"
    note: Optional[str] = None


class RuleType(str, Enum):
    PRESENT = "present"              # value non-empty
    FORMAT = "format"               # regex match
    THRESHOLD = "threshold"         # numeric compare vs a limit
    DEVIATION = "deviation"         # |v - nominal| / nominal <= tol
    PHASE_BALANCE = "phase_balance" # spread across phase values <= tol% of mean
    LOOKUP_TABLE = "lookup_table"   # min value by key, optional temp correction


class Severity(str, Enum):
    ERROR = "error"
    WARN = "warn"


class RuleDef(BaseModel):
    name: str
    type: RuleType
    severity: Severity = Severity.ERROR
    # target field(s)
    field: Optional[str] = None
    fields: Optional[list[str]] = None          # for phase_balance
    # params (interpreted per rule type)
    op: Optional[str] = None                     # threshold: >=, >, <=, <, ==
    limit: Optional[float] = None                # threshold
    nominal_field: Optional[str] = None          # deviation: field holding nameplate value
    nominal: Optional[float] = None              # deviation: literal nominal
    tolerance_pct: Optional[float] = None        # deviation / phase_balance
    pattern: Optional[str] = None                # format
    table: Optional[dict[str, float]] = None     # lookup_table: key -> min value
    key_field: Optional[str] = None              # lookup_table: field holding the key
    message: Optional[str] = None                # custom failure text
    placeholder: bool = False                    # criteria is a stand-in, not final


class TestPageDef(BaseModel):
    id: str
    display_name: str
    # identification: any of these phrases (case-insensitive substring) => match
    title_contains: list[str] = Field(default_factory=list)
    # AND-gate: every phrase here must ALSO be present (structural anchor).
    # Excludes chart/continuation pages that merely repeat the title.
    requires_all: list[str] = Field(default_factory=list)
    standard: Optional[str] = None               # e.g. "IEEE C57.152 / NETA ATS"
    fields: list[FieldDef] = Field(default_factory=list)
    rules: list[RuleDef] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
#  Result side (emitted by the validator)                                      #
# --------------------------------------------------------------------------- #
class FieldValue(BaseModel):
    name: str
    raw: Optional[str] = None
    value: Optional[float] = None                # parsed numeric, when applicable
    present: bool = False


class RuleResult(BaseModel):
    rule: str
    type: RuleType
    severity: Severity
    passed: bool
    field: Optional[str] = None
    value_found: Optional[str] = None
    detail: str = ""
    placeholder: bool = False


class PageResult(BaseModel):
    page_number: int
    identified: bool
    continuation: bool = False        # a chart/continuation page of the test above
    test_id: Optional[str] = None
    test_name: Optional[str] = None
    title_line: Optional[str] = None
    fields: list[FieldValue] = Field(default_factory=list)
    rule_results: list[RuleResult] = Field(default_factory=list)

    @property
    def failures(self) -> list[RuleResult]:
        return [r for r in self.rule_results if not r.passed]

    @property
    def passed(self) -> bool:
        return self.identified and not self.failures


class SubmittalResult(BaseModel):
    source_path: str
    file_name: str
    page_count: int
    pages: list[PageResult] = Field(default_factory=list)

    @property
    def all_failures(self) -> list[tuple[int, RuleResult]]:
        out: list[tuple[int, RuleResult]] = []
        for p in self.pages:
            for r in p.failures:
                out.append((p.page_number, r))
        return out

    @property
    def unidentified_pages(self) -> list[int]:
        # continuation pages belong to a known test -> not "undefined"
        return [p.page_number for p in self.pages
                if not p.identified and not p.continuation]

    @property
    def passed(self) -> bool:
        return all(p.passed for p in self.pages if p.identified)
