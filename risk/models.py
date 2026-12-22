from django.db import models


class RiskCheck(models.Model):
    """One row per rule result from a single evaluate_trade() call (data
    model section 12: "RiskCheck (per rule result)") — the audit trail
    behind every REJECTED/approved trade attempt, including the ones a
    future dashboard preview (FR-RISK-23) would show before submission.
    """

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    symbol = models.CharField(max_length=20, db_index=True)
    rule_id = models.CharField(max_length=20)
    passed = models.BooleanField()
    message = models.CharField(max_length=300)
    trade = models.ForeignKey(
        "journal.Trade", null=True, blank=True, on_delete=models.SET_NULL, related_name="risk_checks"
    )

    class Meta:
        ordering = ["-created_at"]
