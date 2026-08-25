"""
Unit tests for the risk-score → decision mapping (per doc §4.5).
"""

from __future__ import annotations

from gate.agent import _compute_risk_score, _score_to_decision
from gate.config import SETTINGS


def test_low_score_approves():
    score = _compute_risk_score(0.0, 0.0, False, "low")
    assert score < SETTINGS.low_threshold
    assert _score_to_decision(score, "allow") == "approve"


def test_high_score_blocks():
    score = _compute_risk_score(1.0, 1.0, True, "high")
    assert score >= SETTINGS.high_threshold
    assert _score_to_decision(score, "allow") == "block"


def test_medium_score_escalates():
    # Inputs must produce a score in [low_threshold, high_threshold) — i.e. >=0.35 and <0.65.
    # Formula: 0.35*sem + 0.30*drift + 0.25*collusion_flag + 0.10*sens_num.
    # (0.6, 0.6, False, "medium") → 0.21 + 0.18 + 0 + 0.05 = 0.44 → medium band.
    score = _compute_risk_score(0.6, 0.6, False, "medium")
    assert SETTINGS.low_threshold <= score < SETTINGS.high_threshold, score
    assert _score_to_decision(score, "allow") == "escalate"


def test_all_flags_high_blocks():
    """All flags raised → score clamps to 1.0 → block even with OPA allow."""
    score = _compute_risk_score(1.0, 1.0, True, "high")
    assert score >= SETTINGS.high_threshold
    assert _score_to_decision(score, "allow") == "block"


def test_collusion_alone_can_escalate():
    """A pure collusion flag (with high sensitivity) without semantic/drift push us into medium."""
    score = _compute_risk_score(0.0, 0.0, True, "medium")
    # 0 + 0 + 0.25 + 0.05 = 0.30 — that is still approve; bump sensitivity to high.
    score_high = _compute_risk_score(0.0, 0.0, True, "high")
    # 0 + 0 + 0.25 + 0.10 = 0.35 → exactly low_threshold, so escalate.
    assert SETTINGS.low_threshold <= score_high < SETTINGS.high_threshold, score_high
    assert _score_to_decision(score_high, "allow") == "escalate"


def test_opa_deny_wins():
    """OPA saying 'deny' must take precedence over any risk score."""
    assert _score_to_decision(0.0, "deny") == "block"


def test_opa_escalate_wins():
    """OPA saying 'escalate' must take precedence over any risk score."""
    assert _score_to_decision(0.0, "escalate") == "escalate"


def test_unknown_opa_result_fails_closed():
    """An unknown OPA verdict must be treated as denial."""
    assert _score_to_decision(0.0, "phlebotinum") == "block"
