import json

from psycopg import OperationalError

from app.api import UPLOADS_PER_MINUTE
from app.chain import State
from app.storage import sha256
from tests.conftest import EMPLOYER, HOLDER, STRANGER, picture, signed

UPLOAD, VIEW = "завантажити скан", "переглянути"


def upload(client, account=EMPLOYER, request_id=1, content=None, action=UPLOAD, shift=0):
    return client.post(f"/requests/{request_id}/scan", headers=signed(account, action, request_id, shift),
                       files={"file": ("scan.jpg", content if content is not None else picture(), "image/jpeg")})


def test_upload_returns_hash_and_keeps_the_file(client, chain, storage):
    chain.add(1, State.CONSENTED)
    answer = upload(client)
    assert answer.status_code == 200
    assert answer.json() == {"request_id": 1, "sha256": sha256(picture()), "bytes": len(picture()), "matches_certificate": False}
    assert storage.get_scan(1, sha256(picture())) == picture()


def test_upload_tells_when_the_file_is_the_issued_one(client, chain):
    chain.add(1, State.CONSENTED)
    assert upload(client, content=picture(1)).json()["matches_certificate"] is True


def test_only_the_employer_uploads(client, chain):
    chain.add(1, State.CONSENTED)
    assert upload(client, account=HOLDER).status_code == 403
    assert upload(client, account=STRANGER).status_code == 403


def test_expired_or_foreign_signature_is_rejected(client, chain):
    chain.add(1, State.CONSENTED)
    assert upload(client, shift=-600).status_code == 401
    assert upload(client, action=VIEW).status_code == 403  # підпис для іншої дії дає іншу адресу
    broken = client.post("/requests/1/scan", headers={"X-Timestamp": "1", "X-Signature": "0x12"}, files={"file": picture()})
    assert broken.status_code == 401


def test_upload_needs_consent(client, chain):
    chain.add(1, State.REQUESTED)
    assert upload(client).status_code == 409


def test_unknown_request(client):
    assert upload(client, request_id=77).status_code == 404
    assert client.get("/requests/0/status").status_code == 422


def test_large_and_wrong_files_are_rejected(client, chain):
    chain.add(1, State.CONSENTED)
    assert upload(client, content=b"\xff\xd8" + b"0" * 1024 * 1024).status_code == 413
    assert upload(client, content=b"not an image").status_code == 415


def test_upload_rate_is_limited(client, chain):
    chain.add(1, State.CONSENTED)
    codes = [upload(client).status_code for _ in range(UPLOADS_PER_MINUTE + 1)]
    assert codes == [200] * UPLOADS_PER_MINUTE + [429]


def test_report_is_visible_to_both_sides_only(client, chain, storage):
    chain.add(1, State.SUSPICIOUS, picture())
    text = json.dumps({"score": 0.9, "примітка": "текст не змінюється"}, ensure_ascii=False)
    storage.put_report(1, text)
    for account in (EMPLOYER, HOLDER):
        answer = client.get("/requests/1/report", headers=signed(account, VIEW, 1))
        assert answer.status_code == 200 and answer.content.decode() == text
    assert client.get("/requests/1/report", headers=signed(STRANGER, VIEW, 1)).status_code == 403
    assert client.get("/requests/1/report").status_code == 422


def test_replaced_scan_is_not_served(client, chain, storage):
    chain.add(1, State.ANALYZING, picture())
    storage.put_scan(1, picture())
    headers = signed(HOLDER, VIEW, 1)
    assert client.get("/requests/1/scan", headers=headers).content == picture()
    storage.run("UPDATE scans SET content = %s", (picture(5),))
    assert client.get("/requests/1/scan", headers=headers).status_code == 409


def test_status_model_and_health(client, chain):
    chain.add(1, State.ANALYZING, picture())
    assert client.get("/requests/1/status").json()["state"] == "ANALYZING"
    assert client.get("/model").json() == {"name": "тестова модель"}
    assert client.get("/health").json() == {"database": True, "blockchain": True, "latest_block": 11, "oracle_block": None, "pending_jobs": 0}
    chain.failures = 1
    assert client.get("/health").status_code == 503


def test_node_failure_is_explained(client, chain):
    chain.add(1, State.ANALYZING, picture())
    chain.failures = 1
    answer = client.get("/requests/1/status")
    assert answer.status_code == 503 and "Ethereum тимчасово недоступна" in answer.json()["detail"]
    assert client.get("/requests/1/status").status_code == 200


def test_database_failure_is_explained(client, chain, storage, monkeypatch):
    chain.add(1, State.ANALYZING, picture())
    monkeypatch.setattr(storage, "job", lambda _: (_ for _ in ()).throw(OperationalError("немає з'єднання")))
    answer = client.get("/requests/1/status")
    assert answer.status_code == 503 and "База даних" in answer.json()["detail"]


def test_openapi_describes_every_route(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {"/requests/{request_id}/scan", "/requests/{request_id}/report", "/requests/{request_id}/status", "/model", "/health"}
