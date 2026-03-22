from __future__ import annotations

from app.rules.templates import get_rule_templates


def test_rule_templates_include_required_patterns() -> None:
    templates = get_rule_templates()
    names = {str(t.get("name", "")) for t in templates}
    assert "Card Testing - Rapid Low-Value Attempts" in names
    assert "Account Takeover - New Device + High Amount" in names
    assert "Money Mule - Cross-Border Structured Amounts" in names
    assert "First-Party Fraud - Weekend High-Risk Behavior" in names


def test_rule_templates_have_actions_and_conditions() -> None:
    templates = get_rule_templates()
    assert templates
    for t in templates:
        assert isinstance(t.get("conditions"), dict)
        assert isinstance(t.get("actions"), dict)
        assert t.get("category")
        assert t.get("severity")

