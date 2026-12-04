"""Tenants and budgets (SPEC §16): who an envelope or subscription belongs to, who may receive what, and a ledger that
decides whether a model call fits its budgets.

The configuration has the form of schemas/tenants.schema.json. A real deployment assigns tenants from authentication
(TenantDirectory, §7); `publishers` and `subscribers` patterns are how this reference, and the fixtures, write it down.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from . import spec
from .patterns import glob

SCOPES = ("subscription", "tenant", "bus")


def _utc(t: str) -> datetime:
    return datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(timezone.utc)


class Tenancy:
    def __init__(self, config: dict):
        r = spec.validate("tenants", config)
        if not r["valid"]:
            raise ValueError(f"invalid tenants configuration: {r['errors'][0]['message']}")
        self.config = config
        self.tenants = {t["tenant"]: t for t in config["tenants"]}

    def _find(self, key: str, value: str | None) -> str | None:
        if value is None:
            return None
        return next((t["tenant"] for t in self.config["tenants"] if any(glob(p, value) for p in t.get(key, []))), None)

    def publisher_tenant(self, source: str | None) -> str | None:
        """§16.1 Assignment: the tenant of the publisher, never what the envelope says."""
        return self._find("publishers", source)

    def subscriber_tenant(self, subscriber: str) -> str | None:
        return self._find("subscribers", subscriber)

    def may_receive(self, envelope_tenant: str, envelope_topic: str | None, receiver_tenant: str | None) -> bool:
        """§16.1 Isolation: same tenant, or the envelope's tenant shares the topic with the receiver's tenant."""
        if receiver_tenant is None:
            return False
        if receiver_tenant == envelope_tenant:
            return True
        for share in self.tenants.get(envelope_tenant, {}).get("shares", []):
            if (any(glob(p, envelope_topic) for p in share["topics"])
                    and ("*" in share["tenants"] or receiver_tenant in share["tenants"])):
                return True
        return False


class Budgets:
    """§16.2: scopes, fixed UTC windows, reservation before each call, and which policy applies when one runs out."""

    def __init__(self, tenancy: Tenancy, subscriptions: dict[str, dict] | None = None):
        self.tenancy = tenancy
        self.subscriptions = subscriptions if subscriptions is not None else {}
        self.used: dict[tuple, int] = defaultdict(int)   # (scope, id, window) -> tokens

    def _limits(self, scope: str, ident: str | None) -> tuple[dict, str]:
        """[(window, limit)] for a scope, and its on_exhausted."""
        if scope == "subscription":
            mp = (self.subscriptions.get(ident) or {}).get("model_policy") or {}
            lim = {"hour": mp["budget_tokens_per_hour"]} if "budget_tokens_per_hour" in mp else {}
            return lim, mp.get("on_budget_exhausted", "threshold")
        b = (self.tenancy.config.get("bus_budget") if scope == "bus"
             else self.tenancy.tenants.get(ident, {}).get("budget")) or {}
        lim = {}
        if "tokens_per_hour" in b:
            lim["hour"] = b["tokens_per_hour"]
        if "tokens_per_day" in b:
            lim["day"] = b["tokens_per_day"]
        return lim, b.get("on_exhausted", "threshold")

    @staticmethod
    def _window(kind: str, at: datetime) -> str:
        return at.strftime("%Y-%m-%dT%H") if kind == "hour" else at.strftime("%Y-%m-%d")

    def _scopes(self, subscriber: str | None, tenant: str | None):
        out = []
        if subscriber is not None:
            out.append(("subscription", subscriber))
        if tenant is not None:
            out.append(("tenant", tenant))
        out.append(("bus", "bus"))
        return out

    def request(self, at_time: str, estimate: int, actual: int | None = None, subscriber: str | None = None,
                tenant: str | None = None) -> dict:
        """One model call. `subscriber` for work charged to a subscription (its tenant is looked up); `tenant` alone
        for work done once per envelope or for brief and ask. Returns {"allowed", "budget_scope", "fallback"}."""
        if subscriber is not None and tenant is None:
            tenant = self.tenancy.subscriber_tenant(subscriber)
        at = _utc(at_time)
        scopes = self._scopes(subscriber, tenant)
        for scope, ident in scopes:
            limits, _ = self._limits(scope, ident)
            for kind, limit in limits.items():
                if limit - self.used[(scope, ident, self._window(kind, at))] < estimate:
                    _, policy = self._limits(scope, ident)
                    sub_policy = self._limits("subscription", subscriber)[1] if subscriber else "threshold"
                    skip = "skip" in (policy, sub_policy)
                    return {"allowed": False, "budget_scope": scope, "fallback": "skip" if skip else "threshold"}
        charged = estimate if actual is None else actual
        for scope, ident in scopes:
            for kind in self._limits(scope, ident)[0]:
                self.used[(scope, ident, self._window(kind, at))] += charged
        return {"allowed": True, "budget_scope": None, "fallback": None}

    def status(self, tenant: str, at_time: str) -> list[dict]:
        """budget_status (§9.1) for one tenant: its own scope and its subscriptions'."""
        at = _utc(at_time)
        out = []
        limits, policy = self._limits("tenant", tenant)
        for kind, limit in limits.items():
            out.append({"scope": "tenant", "id": tenant, "window": kind, "limit": limit,
                        "used": self.used[("tenant", tenant, self._window(kind, at))], "on_exhausted": policy})
        for name in self.subscriptions:
            if self.tenancy.subscriber_tenant(name) == tenant:
                limits, policy = self._limits("subscription", name)
                for kind, limit in limits.items():
                    out.append({"scope": "subscription", "id": name, "window": kind, "limit": limit,
                                "used": self.used[("subscription", name, self._window(kind, at))],
                                "on_exhausted": policy})
        return out
