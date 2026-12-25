import json

import pytest

from app.chain import State
from app.oracle import Oracle
from app.storage import IntegrityError, sha256
from tests.conftest import FakeDetector, picture


@pytest.fixture
def oracle(chain, storage):
    return Oracle(chain, storage, FakeDetector(), interval=0)


def test_event_becomes_a_verdict(oracle, chain, storage):
    chain.add(1, State.ANALYZING, picture())
    storage.put_scan(1, picture())
    oracle.step()
    request_id, tampered, score, version, scan_hash, report_hash = chain.verdicts[0]
    assert (request_id, tampered, score, version, scan_hash) == (1, True, 9_000, 1, sha256(picture()))
    text = storage.get_report(1)
    assert sha256(text.encode()) == report_hash
    assert json.loads(text)["inputHash"] == sha256(picture())
    assert storage.job(1)["status"] == "done"


def test_restart_does_not_repeat_the_verdict(oracle, chain, storage):
    chain.add(1, State.ANALYZING, picture())
    storage.put_scan(1, picture())
    oracle.step()
    Oracle(chain, storage, FakeDetector(), interval=0).step()
    assert len(chain.verdicts) == 1


def test_crash_after_sending_is_recovered(oracle, chain, storage):
    """Транзакцію надіслано, але сервіс упав до запису в базу."""
    chain.add(1, State.ANALYZING, picture())
    storage.put_scan(1, picture())
    oracle.collect()
    chain.send_verdict(1, True, 9_000, 1, sha256(picture()), "0x" + "cc" * 32)
    oracle.step()
    assert len(chain.verdicts) == 1 and storage.job(1)["status"] == "done"


def test_network_failure_is_retried(oracle, chain, storage):
    chain.add(1, State.ANALYZING, picture())
    storage.put_scan(1, picture())
    oracle.collect()
    chain.failures = 2
    for _ in range(2):
        oracle.process(storage.due_jobs()[0])
    assert storage.job(1)["attempts"] == 2 and not chain.verdicts
    oracle.step()
    assert len(chain.verdicts) == 1 and storage.job(1)["status"] == "done"


def test_retry_delay_doubles(chain, storage):
    oracle = Oracle(chain, storage, FakeDetector(), interval=5)
    chain.add(1, State.ANALYZING, picture())
    oracle.collect()
    delays = []
    for _ in range(3):
        chain.failures = 1
        oracle.process(storage.job(1))
        row = storage.run("SELECT extract(epoch FROM next_attempt - updated_at) AS delay FROM oracle_jobs")[0]
        delays.append(round(float(row["delay"])))
    assert delays == [5, 10, 20] and storage.due_jobs() == []


def test_replaced_file_stops_the_oracle(oracle, chain, storage):
    chain.add(1, State.ANALYZING, picture())
    storage.put_scan(1, picture())
    storage.run("UPDATE scans SET content = %s", (picture(5),))
    oracle.step()
    assert not chain.verdicts and oracle.detector.calls == 0
    assert storage.job(1)["status"] == "failed" and "не збігається" in storage.job(1)["error"]


def test_expired_request_is_skipped(oracle, chain, storage):
    chain.add(1, State.ANALYZING, picture())
    oracle.collect()
    chain.add(1, State.EXPIRED, picture())
    oracle.step()
    assert storage.job(1)["status"] == "skipped" and not chain.verdicts


def test_unregistered_model_waits(oracle, chain, storage):
    chain.add(1, State.ANALYZING, picture())
    storage.put_scan(1, picture())
    chain.models = {}
    oracle.step()
    assert not chain.verdicts and storage.job(1)["status"] == "pending"
    chain.models = {"0xmodel": 3}
    oracle.step()
    assert chain.verdicts[0][3] == 3


def test_old_scans_are_deleted_and_operations_are_logged(oracle, chain, storage):
    storage.put_scan(1, picture())
    storage.run("UPDATE scans SET delete_after = now() - interval '1 minute'")
    oracle.step()
    with pytest.raises(IntegrityError):
        storage.get_scan(1, sha256(picture()))
    assert storage.run("SELECT action FROM operations")[-1]["action"] == "видалено прострочені скани"
