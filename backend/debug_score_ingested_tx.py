from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.db.database import AsyncSessionLocal
from app.ml.feature_engineering import build_feature_vector
from app.models.transaction import Transaction
from app.models.entity import Entity
from app.services.fraud_detection_service import FraudDetectionService
from app.services.risk_scoring_service import get_risk_thresholds
from app.models.system_setting import SystemSetting


async def main() -> None:
    tx_id = sys.argv[1] if len(sys.argv) > 1 else ""
    if not tx_id:
        print("usage: debug_score_ingested_tx.py <tx_id>")
        return

    async with AsyncSessionLocal() as session:
        tx = await session.scalar(select(Transaction).where(Transaction.id == tx_id))
        if not tx:
            print("tx_not_found", tx_id)
            return
        entity = await session.scalar(select(Entity).where(Entity.id == tx.source_entity_id))
        if not entity:
            print("entity_not_found", tx.source_entity_id)
            return

        features_res = await build_feature_vector(session=session, tx=tx, entity=entity)

        thresholds = await get_risk_thresholds(session)
        auto_block_row = await session.scalar(
            select(SystemSetting).where(SystemSetting.key == "auto_block_threshold")
        )
        auto_block_threshold = float(auto_block_row.value) if auto_block_row is not None else 0.8

        res = FraudDetectionService.score_transaction_with_features(
            tx=tx,
            features=features_res.features,
            thresholds=thresholds,
            auto_block_threshold=auto_block_threshold,
            # keep ML/rules disabled for deterministic computation
        )

        status_val = getattr(res.status, "value", res.status)
        alert_type_val = getattr(res.alert_type, "value", res.alert_type)
        alert_sev_val = getattr(res.alert_severity, "value", res.alert_severity)

        print("tx_status", getattr(tx.status, "value", tx.status))
        print("tx_fraud_score", tx.fraud_score)
        print("computed_overall", res.overall_score)
        print("computed_status", status_val)
        print("risk_level", getattr(res.risk_level, "value", res.risk_level))
        print("alert_created", res.alert_created)
        print("alert_severity", alert_sev_val)
        print("alert_type", alert_type_val)
        print("component_scores", res.component_scores)
        print("velocity_inputs", {k: features_res.features.get(k) for k in ["entity_count_24h", "entity_sum_amount_24h", "amount_zscore", "is_new_device"]})


if __name__ == "__main__":
    asyncio.run(main())

