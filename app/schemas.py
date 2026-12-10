"""Typed contracts shared by the extractor, the rule engine and the doc generator."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Verdict(str, Enum):
    ELIGIBLE = "ELIGIBLE"
    CONDITIONAL = "CONDITIONALLY_ELIGIBLE"
    INELIGIBLE = "NOT_ELIGIBLE"


class Severity(str, Enum):
    HARD = "hard"        # failing this disqualifies the firm outright
    ACTION = "action"    # firm still qualifies, but something must be closed before submission
    INFO = "info"        # advisory only


@dataclass
class CheckResult:
    criterion_id: str
    label: str
    passed: bool
    severity: Severity
    required: str
    actual: str
    margin: str = ""
    reason: str = ""
    source_clause: str | None = None
    source_page: int | None = None
    confidence: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "criterion_id": self.criterion_id,
            "label": self.label,
            "passed": self.passed,
            "severity": self.severity.value,
            "required": self.required,
            "actual": self.actual,
            "margin": self.margin,
            "reason": self.reason,
            "source_clause": self.source_clause,
            "source_page": self.source_page,
            "confidence": self.confidence,
        }


@dataclass
class FirmScorecard:
    firm_id: str
    legal_name: str
    constitution: str
    verdict: Verdict = Verdict.ELIGIBLE
    headline: str = ""
    checks: list[CheckResult] = field(default_factory=list)
    action_items: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    emd_payable_inr: int = 0
    emd_exempt: bool = False
    documents: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "firm_id": self.firm_id,
            "legal_name": self.legal_name,
            "constitution": self.constitution,
            "verdict": self.verdict.value,
            "headline": self.headline,
            "checks": [c.to_dict() for c in self.checks],
            "action_items": self.action_items,
            "blockers": self.blockers,
            "emd_payable_inr": self.emd_payable_inr,
            "emd_exempt": self.emd_exempt,
            "documents": self.documents,
            "metrics": self.metrics,
        }
