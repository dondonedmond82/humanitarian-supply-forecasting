"""Paths and configuration."""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = Path(os.environ.get("SUPPLY_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "supply.sqlite"


def load_yaml(name: str, config_dir: Path = CONFIG_DIR) -> dict:
    with open(config_dir / name, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def settings(config_dir: Path = CONFIG_DIR) -> dict:
    return load_yaml("settings.yaml", config_dir)


def alert_rules(config_dir: Path = CONFIG_DIR) -> dict:
    return load_yaml("alerts.yaml", config_dir)


def sites_frame(cfg: dict) -> pd.DataFrame:
    return pd.DataFrame(cfg["sites"])


def items_frame(cfg: dict) -> pd.DataFrame:
    return pd.DataFrame(cfg["items"])
