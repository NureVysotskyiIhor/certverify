"""Точка входу: API та сервіс-оракул в одному процесі. Запуск: uvicorn app.main:app"""
import logging
import threading
from contextlib import asynccontextmanager

from .api import create_app
from .chain import Chain
from .config import load
from .detector import MODELS, Detector
from .oracle import Oracle
from .storage import Storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


def build():
    settings = load()
    chain, storage = Chain(settings), Storage(settings.database_url, settings.retention_days)
    detector = Detector()
    card = {**detector.manifest["card"], "hash": detector.model_hash, "text": (MODELS / "MODEL_CARD.md").read_text(encoding="utf8")}
    app = create_app(settings, chain, storage, card)
    if chain.account is None:
        logging.warning("ORACLE_PRIVATE_KEY не задано: працює лише API")
        return app
    oracle = Oracle(chain, storage, detector)

    @asynccontextmanager
    async def lifespan(_):
        thread = threading.Thread(target=oracle.run, name="oracle", daemon=True)
        thread.start()
        yield
        oracle.stopped.set()
        thread.join(timeout=30)

    app.router.lifespan_context = lifespan
    return app


app = build()
