"""Налаштування зі змінних середовища. Ключ оракула є лише тут і ніколи не потрапляє в журнал."""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    rpc_url: str
    journal: str
    certificates: str
    start_block: int
    database_url: str
    oracle_key: str = field(repr=False)
    chain_id: int = 31337
    retention_days: int = 30
    max_upload: int = 10 * 1024 * 1024
    allowed_origin: str = "http://localhost:5173"
    gas_price: int | None = None  # wei; None – ціну визначає вузол


def load() -> Settings:
    network = os.environ.get("NETWORK", "localhost")
    deployment = json.loads((ROOT / "contracts" / "deployments" / f"{network}.json").read_text(encoding="utf8"))
    default_rpc = "https://ethereum-sepolia-rpc.publicnode.com" if network == "sepolia" else "http://127.0.0.1:8545"
    return Settings(
        rpc_url=os.environ.get("RPC_URL") or default_rpc,
        journal=deployment["journal"], certificates=deployment["certificates"], start_block=deployment["block"],
        chain_id=11155111 if network == "sepolia" else 31337,
        database_url=os.environ["DATABASE_URL"], oracle_key=os.environ.get("ORACLE_PRIVATE_KEY", ""),
        retention_days=int(os.environ.get("SCAN_RETENTION_DAYS", 30)),
        max_upload=int(os.environ.get("MAX_UPLOAD_MB", 10)) * 1024 * 1024,
        gas_price=int(float(os.environ.get("SEPOLIA_GAS_PRICE_GWEI") or 0.05) * 10**9) if network == "sepolia" else None,
        allowed_origin=os.environ.get("WEB_ORIGIN", "http://localhost:5173"),
    )
