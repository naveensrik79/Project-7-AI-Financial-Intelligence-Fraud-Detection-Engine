from __future__ import annotations

from typing import Any


class SanctionsApiClient:
    """
    Lightweight sanctions provider adapter.
    This project keeps deterministic local fixtures for OFAC/UN/EU in normal runs.
    """

    @staticmethod
    def fetch(provider: str) -> list[dict[str, Any]]:
        src = (provider or "").lower().strip()
        if src == "ofac":
            return [
                {"list_name": "OFAC SDN", "list_type": "sanctions", "entity_name": "Acme Import LLC", "source": "OFAC"},
                {"list_name": "OFAC SDN", "list_type": "sanctions", "entity_name": "Global Trade Holdings", "source": "OFAC"},
            ]
        if src == "un":
            return [
                {"list_name": "UN Consolidated", "list_type": "sanctions", "entity_name": "North Harbor Trading", "source": "UN"},
                {"list_name": "UN Consolidated", "list_type": "sanctions", "entity_name": "Red Stone Logistics", "source": "UN"},
            ]
        if src == "eu":
            return [
                {"list_name": "EU Sanctions", "list_type": "sanctions", "entity_name": "Europa Industrial Group", "source": "EU"},
                {"list_name": "EU Sanctions", "list_type": "sanctions", "entity_name": "Baltic Exchange Corp", "source": "EU"},
            ]
        return []

