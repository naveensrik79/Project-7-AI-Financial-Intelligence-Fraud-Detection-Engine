"""
Data preparation utilities for FinShield AI ML training pipeline.

Supports loading from SQLite database or generating synthetic fraud datasets.
"""
from __future__ import annotations

import json
import logging
import random
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

logger = logging.getLogger(__name__)

# ─── Feature columns used across all models ──────────────────────────────────
FEATURE_COLUMNS: list[str] = [
    # Transaction features
    "tx_amount", "tx_amount_log", "hour_of_day", "day_of_week",
    "hour_sin", "hour_cos", "dow_sin", "dow_cos",
    "tx_channel_hash", "tx_type_hash", "tx_country_hash", "tx_mcc_hash",
    "card_present",
    # Entity features
    "entity_risk_level", "kyc_status_num", "account_age_days",
    # Velocity — 1h window
    "count_1h", "sum_amount_1h", "avg_amount_1h",
    # Velocity — 6h window
    "count_6h", "sum_amount_6h", "avg_amount_6h",
    # Velocity — 24h window
    "count_24h", "sum_amount_24h", "avg_amount_24h", "unique_countries_24h",
    # Velocity — 7d window
    "count_7d", "sum_amount_7d", "avg_amount_7d", "std_amount_7d",
    # Velocity — 30d window
    "count_30d", "sum_amount_30d", "avg_amount_30d", "std_amount_30d",
    "unique_countries_30d", "unique_mccs_30d",
    # Behavioral
    "amount_zscore", "amount_vs_mean_ratio", "time_deviation",
    "new_device_flag", "new_ip_flag", "device_freq_30d", "ip_freq_30d",
    "country_change_freq",
    # Network
    "in_degree_30d", "out_degree_30d", "cluster_coeff_proxy",
    "connected_component_size",
    # Geographic / IP risk
    "country_risk_score", "ip_risk_score",
]

TARGET_COLUMN = "is_fraud"


# ─── Synthetic data generation ────────────────────────────────────────────────

def generate_synthetic_dataset(
    n_samples: int = 15_000,
    fraud_rate: float = 0.04,
    random_seed: int = 42,
) -> pd.DataFrame:
    """Generate a realistic synthetic fraud detection dataset.

    Args:
        n_samples: Total number of transaction records.
        fraud_rate: Fraction of fraudulent transactions (approx 4%).
        random_seed: Reproducibility seed.

    Returns:
        DataFrame with FEATURE_COLUMNS + is_fraud column.
    """
    rng = np.random.default_rng(random_seed)
    n_fraud = int(n_samples * fraud_rate)
    n_legit = n_samples - n_fraud

    rows = []

    def make_row(is_fraud: bool) -> dict:
        fraud = is_fraud
        amount = float(
            rng.lognormal(mean=4.5 if not fraud else 5.5, sigma=1.2)
        )
        amount = min(amount, 50_000.0)
        hour = int(rng.integers(0, 24))
        if fraud:
            # Fraud tends late night
            hour = int(rng.choice([1, 2, 3, 4, 22, 23], p=[0.15, 0.2, 0.2, 0.15, 0.15, 0.15]))
        dow = int(rng.integers(0, 7))
        channel = int(rng.choice([0, 1, 2, 3, 4, 5]))
        tx_type = int(rng.choice([0, 1, 2, 3, 4]))
        country = int(rng.choice([10, 20, 30, 40, 50, 99], p=[0.4, 0.2, 0.15, 0.1, 0.1, 0.05]))
        if fraud:
            country = int(rng.choice([30, 40, 50, 99], p=[0.3, 0.3, 0.25, 0.15]))
        mcc = int(rng.integers(1, 100))
        card_present = 1 if not fraud and rng.random() > 0.3 else 0
        entity_risk = float(rng.uniform(0.6, 1.0) if fraud else rng.uniform(0.0, 0.5))
        kyc_num = int(rng.choice([0, 1, 2, 3], p=[0.1, 0.6, 0.2, 0.1]))
        account_age = int(rng.integers(1, 365 * 5))

        # Velocity (fraud has higher counts)
        base_1h = rng.integers(3, 15) if fraud else rng.integers(0, 3)
        base_24h = rng.integers(10, 50) if fraud else rng.integers(1, 10)
        base_7d = rng.integers(30, 150) if fraud else rng.integers(3, 40)
        base_30d = rng.integers(80, 400) if fraud else rng.integers(10, 120)

        # Behavioral scores
        amount_mean = float(rng.lognormal(mean=4.0, sigma=0.8))
        amount_std = amount_mean * float(rng.uniform(0.3, 0.8))
        amount_zscore = (amount - amount_mean) / (amount_std + 1e-6)
        amount_vs_mean = amount / (amount_mean + 1e-6)
        time_dev = float(rng.uniform(8.0, 16.0)) if fraud else float(rng.uniform(0.5, 3.0))

        new_device = 1 if fraud and rng.random() > 0.5 else 0
        new_ip = 1 if fraud and rng.random() > 0.4 else 0
        device_freq = int(rng.integers(1, 5) if fraud else rng.integers(5, 50))
        ip_freq = int(rng.integers(1, 4) if fraud else rng.integers(5, 40))
        country_change = float(rng.uniform(0.3, 1.0)) if fraud else float(rng.uniform(0.0, 0.15))

        # Network
        in_deg = int(rng.integers(2, 20) if fraud else rng.integers(0, 5))
        out_deg = int(rng.integers(5, 30) if fraud else rng.integers(1, 8))
        cluster = float(rng.uniform(0.4, 0.9) if fraud else rng.uniform(0.0, 0.4))
        comp_size = int(rng.integers(10, 50) if fraud else rng.integers(1, 10))

        country_risk = float(rng.uniform(0.5, 1.0) if country in [30, 40, 50, 99] else rng.uniform(0.0, 0.3))
        ip_risk = float(rng.uniform(0.4, 0.9) if fraud else rng.uniform(0.0, 0.25))

        return {
            "tx_amount": round(amount, 4),
            "tx_amount_log": round(float(np.log1p(amount)), 6),
            "hour_of_day": hour,
            "day_of_week": dow,
            "hour_sin": round(float(np.sin(2 * np.pi * hour / 24)), 6),
            "hour_cos": round(float(np.cos(2 * np.pi * hour / 24)), 6),
            "dow_sin": round(float(np.sin(2 * np.pi * dow / 7)), 6),
            "dow_cos": round(float(np.cos(2 * np.pi * dow / 7)), 6),
            "tx_channel_hash": channel,
            "tx_type_hash": tx_type,
            "tx_country_hash": country,
            "tx_mcc_hash": mcc,
            "card_present": card_present,
            "entity_risk_level": round(entity_risk, 4),
            "kyc_status_num": kyc_num,
            "account_age_days": account_age,
            "count_1h": int(base_1h),
            "sum_amount_1h": round(float(base_1h * amount * rng.uniform(0.8, 1.2)), 2),
            "avg_amount_1h": round(amount * float(rng.uniform(0.9, 1.1)), 2),
            "count_6h": int(base_1h * 3),
            "sum_amount_6h": round(float(base_1h * 3 * amount * rng.uniform(0.8, 1.2)), 2),
            "avg_amount_6h": round(amount * float(rng.uniform(0.85, 1.15)), 2),
            "count_24h": int(base_24h),
            "sum_amount_24h": round(float(base_24h * amount * rng.uniform(0.7, 1.3)), 2),
            "avg_amount_24h": round(amount * float(rng.uniform(0.8, 1.2)), 2),
            "unique_countries_24h": int(rng.integers(1, 4) if fraud else 1),
            "count_7d": int(base_7d),
            "sum_amount_7d": round(float(base_7d * amount * rng.uniform(0.6, 1.4)), 2),
            "avg_amount_7d": round(amount * float(rng.uniform(0.75, 1.25)), 2),
            "std_amount_7d": round(amount * float(rng.uniform(0.2, 0.6)), 2),
            "count_30d": int(base_30d),
            "sum_amount_30d": round(float(base_30d * amount * rng.uniform(0.5, 1.5)), 2),
            "avg_amount_30d": round(amount * float(rng.uniform(0.7, 1.3)), 2),
            "std_amount_30d": round(amount * float(rng.uniform(0.3, 0.8)), 2),
            "unique_countries_30d": int(rng.integers(2, 6) if fraud else rng.integers(1, 3)),
            "unique_mccs_30d": int(rng.integers(3, 12)),
            "amount_zscore": round(float(amount_zscore), 4),
            "amount_vs_mean_ratio": round(float(amount_vs_mean), 4),
            "time_deviation": round(float(time_dev), 4),
            "new_device_flag": new_device,
            "new_ip_flag": new_ip,
            "device_freq_30d": device_freq,
            "ip_freq_30d": ip_freq,
            "country_change_freq": round(float(country_change), 4),
            "in_degree_30d": in_deg,
            "out_degree_30d": out_deg,
            "cluster_coeff_proxy": round(float(cluster), 4),
            "connected_component_size": comp_size,
            "country_risk_score": round(float(country_risk), 4),
            "ip_risk_score": round(float(ip_risk), 4),
            TARGET_COLUMN: int(fraud),
        }

    for _ in range(n_fraud):
        rows.append(make_row(True))
    for _ in range(n_legit):
        rows.append(make_row(False))

    df = pd.DataFrame(rows)
    # Shuffle
    df = df.sample(frac=1, random_state=random_seed).reset_index(drop=True)
    logger.info("Generated synthetic dataset: %d rows, fraud rate=%.2f%%",
                len(df), df[TARGET_COLUMN].mean() * 100)
    return df


def load_transaction_dataset(
    db_path: str,
    limit: int = 50_000,
) -> pd.DataFrame:
    """Load transactions from a SQLite database file.

    Requires tables: transactions, entities.
    Falls back to synthetic data if the DB is empty or tables are missing.

    Args:
        db_path: Path to SQLite .db file.
        limit: Max rows to load.

    Returns:
        DataFrame with FEATURE_COLUMNS + is_fraud column.
    """
    try:
        import sqlite3
        con = sqlite3.connect(db_path)
        query = f"""
            SELECT
                t.amount         AS tx_amount,
                t.transaction_type AS tx_type,
                t.channel,
                t.fraud_score,
                t.risk_level,
                t.country_code,
                t.card_present,
                t.processed_at,
                e.risk_score     AS entity_risk,
                e.risk_level     AS entity_risk_level_str,
                e.kyc_status
            FROM transactions t
            LEFT JOIN entities e ON e.id = t.source_entity_id
            WHERE t.fraud_score IS NOT NULL
            ORDER BY t.processed_at DESC
            LIMIT {limit}
        """
        df_raw = pd.read_sql(query, con)
        con.close()

        if len(df_raw) < 100:
            logger.warning("DB has < 100 labeled rows — using synthetic data")
            return generate_synthetic_dataset(n_samples=15_000)

        # Map raw DB data to feature vector
        df = _map_db_to_features(df_raw)
        logger.info("Loaded %d rows from %s", len(df), db_path)
        return df

    except Exception as exc:
        logger.warning("Could not load from DB (%s) — using synthetic data: %s", db_path, exc)
        return generate_synthetic_dataset(n_samples=15_000)


def _map_db_to_features(df_raw: pd.DataFrame) -> pd.DataFrame:
    """Map raw DB columns to the ML feature schema."""
    df = pd.DataFrame()
    df["tx_amount"] = df_raw["tx_amount"].fillna(0.0).astype(float)
    df["tx_amount_log"] = np.log1p(df["tx_amount"])
    df["hour_of_day"] = pd.to_datetime(df_raw.get("processed_at", "2025-01-01")).dt.hour.fillna(12)
    df["day_of_week"] = pd.to_datetime(df_raw.get("processed_at", "2025-01-01")).dt.dayofweek.fillna(0)
    df["hour_sin"] = np.sin(2 * np.pi * df["hour_of_day"] / 24)
    df["hour_cos"] = np.cos(2 * np.pi * df["hour_of_day"] / 24)
    df["dow_sin"] = np.sin(2 * np.pi * df["day_of_week"] / 7)
    df["dow_cos"] = np.cos(2 * np.pi * df["day_of_week"] / 7)
    df["entity_risk_level"] = df_raw.get("entity_risk", 0.0).fillna(0.0).astype(float)

    # Fill remaining features with 0 (not available from DB without velocity queries)
    for col in FEATURE_COLUMNS:
        if col not in df.columns:
            df[col] = 0.0

    # Label: fraud_score >= 0.7 → fraud
    fraud_score = df_raw.get("fraud_score", pd.Series([0.0] * len(df_raw))).fillna(0.0)
    df[TARGET_COLUMN] = (fraud_score >= 0.7).astype(int)
    return df[FEATURE_COLUMNS + [TARGET_COLUMN]]


# ─── Dataset I/O ──────────────────────────────────────────────────────────────

def save_dataset(df: pd.DataFrame, path: str) -> None:
    """Save dataset as parquet."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(p, index=False, compression="snappy")
    logger.info("Saved dataset → %s (%d rows)", path, len(df))


def load_dataset(path: str) -> pd.DataFrame:
    """Load dataset from parquet."""
    return pd.read_parquet(path)


# ─── Train/Val/Test split ─────────────────────────────────────────────────────

def split_dataset(
    df: pd.DataFrame,
    test_size: float = 0.15,
    val_size: float = 0.10,
    random_seed: int = 42,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Stratified split into train / validation / test sets.

    Args:
        df: Full dataset with TARGET_COLUMN.
        test_size: Fraction for test set.
        val_size: Fraction for validation set (of remaining after test).
        random_seed: Reproducibility seed.

    Returns:
        (train_df, val_df, test_df)
    """
    y = df[TARGET_COLUMN]
    train_val, test = train_test_split(df, test_size=test_size, stratify=y, random_state=random_seed)
    y_tv = train_val[TARGET_COLUMN]
    train, val = train_test_split(train_val, test_size=val_size / (1 - test_size), stratify=y_tv, random_state=random_seed)

    logger.info(
        "Split: train=%d (fraud=%.1f%%), val=%d, test=%d",
        len(train), train[TARGET_COLUMN].mean() * 100, len(val), len(test),
    )
    return train, val, test


def get_feature_matrix(df: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray]:
    """Return (X, y) numpy arrays from a dataset DataFrame."""
    X = df[FEATURE_COLUMNS].fillna(0.0).values.astype(np.float32)
    y = df[TARGET_COLUMN].values.astype(np.float32)
    return X, y
