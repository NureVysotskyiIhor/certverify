"""Тести API та оракула. База – справжній PostgreSQL (TEST_DATABASE_URL), контракт і модель замінено простими копіями."""
import os
import time
from dataclasses import replace

import cv2
import numpy as np
import pytest
from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient

from app import auth
from app.api import create_app
from app.chain import Request, State
from app.config import Settings
from app.detector import Verdict
from app.storage import Storage, sha256

EMPLOYER, HOLDER, STRANGER = (Account.from_key(bytes([n]) * 32) for n in (1, 2, 3))
JOURNAL = "0x" + "9f" * 20
ZERO = "0x" + "00" * 32


def picture(seed: int = 0) -> bytes:
    noise = np.random.default_rng(seed).integers(180, 255, (640, 900, 3), np.uint8)
    return cv2.imencode(".jpg", cv2.GaussianBlur(noise, (0, 0), 2), [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()


class FakeChain:
    """Контракт у пам'яті: ті самі правила переходів, що й у VerificationJournal."""
    class journal:
        address = JOURNAL

    class account:
        address = STRANGER.address

    def __init__(self):
        self.requests, self.events, self.block, self.start_block = {}, [], 10, 1
        self.verdicts, self.failures, self.models = [], 0, {"0xmodel": 1}

    def add(self, request_id: int, state: State, scan: bytes | None = None) -> None:
        self.requests[request_id] = Request(EMPLOYER.address, HOLDER.address, state, 0, 0, 1, sha256(scan) if scan else ZERO, ZERO)
        if state == State.ANALYZING:
            self.block += 1
            self.events.append((self.block, request_id, sha256(scan)))

    def _node(self) -> None:
        if self.failures:
            self.failures -= 1
            raise ConnectionError("вузол недоступний")

    def request(self, request_id):
        self._node()
        return self.requests.get(request_id)

    def certificate_hash(self, token_id):
        return sha256(picture(1))

    def model_version(self, model_hash):
        return self.models.get(model_hash)

    def latest_block(self):
        self._node()
        return self.block

    def scans(self, first, last):
        return [(i, h, "0x" + "aa" * 32) for block, i, h in self.events if first <= block <= last]

    def send_verdict(self, request_id, tampered, score_bps, version, scan_hash, report_hash):
        assert self.requests[request_id].state == State.ANALYZING, "контракт відхилив би друге рішення"
        self.verdicts.append((request_id, tampered, score_bps, version, scan_hash, report_hash))
        self.requests[request_id] = replace(self.requests[request_id], state=State.SUSPICIOUS if tampered else State.CLEAN, report_hash=report_hash)
        return "0x" + "bb" * 32

    def wait(self, tx):
        return True


class FakeDetector:
    model_hash = "0xmodel"

    def __init__(self):
        self.calls = 0

    def analyse(self, content: bytes) -> Verdict:
        self.calls += 1
        return Verdict(tampered=True, score_bps=9_000, details={"score": 0.9, "regions": []})


@pytest.fixture
def storage():
    store = Storage(os.environ.get("TEST_DATABASE_URL", "postgresql://postgres@127.0.0.1:5432/certverify_test"))
    store.run("TRUNCATE scans, reports, oracle_jobs, oracle_cursor, operations")
    yield store
    store.close()


@pytest.fixture
def chain():
    return FakeChain()


@pytest.fixture
def client(chain, storage):
    settings = Settings(rpc_url="", journal=JOURNAL, certificates="", start_block=1, database_url="", oracle_key="", max_upload=1024 * 1024)
    return TestClient(create_app(settings, chain, storage, {"name": "тестова модель"}))


def signed(account, action: str, request_id: int, shift: int = 0) -> dict:
    timestamp = int(time.time()) + shift
    text = auth.message(action, request_id, timestamp, 31337, JOURNAL)
    signature = account.sign_message(encode_defunct(text=text)).signature.to_0x_hex()
    return {"X-Timestamp": str(timestamp), "X-Signature": signature}
