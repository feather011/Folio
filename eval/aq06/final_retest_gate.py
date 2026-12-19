"""Final Retest 的独立账本边界，复用 AQ-02 的预留与统一出站节流。"""
from decimal import Decimal

from eval.aq02.provider import Gate, QUOTA_PERIOD, validate_billing


class FinalRetestGate(Gate):
    MAX_BUSINESS = 240
    MAX_QUOTA = 31
    MAX_HTTP = 271
    MAX_USD = Decimal("8.709120")
    AQ_CAP = Decimal("30")

    def __init__(self, folder, grant, prior_aq_reserved):
        prior = Decimal(str(prior_aq_reserved))
        if not prior.is_finite() or prior < 0:
            raise ValueError("Invalid prior AQ reservation")
        amount = Decimal(str(grant["max_usd"]))
        count = grant["max_requests"]
        validate_billing(grant)
        if (grant.get("approved") is not True
                or grant.get("provider") != "minimax" or grant.get("model") != "MiniMax-M2.7"
                or type(count) is not int or count < 1 or count > self.MAX_BUSINESS
                or not amount.is_finite() or amount <= 0 or amount > self.MAX_USD
                or prior + amount > self.AQ_CAP):
            raise ValueError("Final Retest authorization exceeds the allowed budget")
        super().__init__(folder, grant)
        self.quota_count = 0
        self.http_count = 0

    def has_capacity(self):
        # 第 1、9、17... 次业务请求前查询账户；按最坏情况同时预留两个出站名额。
        next_count = self.count + 1
        quota_due = (next_count - 1) % QUOTA_PERIOD == 0
        return (super().has_capacity() and next_count <= self.MAX_BUSINESS
                and self.http_count + 1 + int(quota_due) <= self.MAX_HTTP
                and self.quota_count + int(quota_due) <= self.MAX_QUOTA)

    async def start_request(self, kind):
        if (kind not in {"quota", "count", "generate"} or self.pending is None
                or self.http_count >= self.MAX_HTTP
                or (kind == "quota" and self.quota_count >= self.MAX_QUOTA)):
            self.blocked = True
            raise RuntimeError("Final Retest HTTP budget unavailable")
        await super().start_request(kind)
        self.http_count += 1
        if kind == "quota":
            self.quota_count += 1
