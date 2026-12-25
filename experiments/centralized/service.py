"""Той самий головний сценарій без блокчейну: звичайний сервер, PostgreSQL і та сама модель. Лише для порівняння.

Права визначає сервер: користувача впізнає за токеном із таблиці users, історію зберігає у звичайній таблиці.
"""
import os
import queue
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.detector import Detector, check_image, sha256  # noqa: E402

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id SERIAL PRIMARY KEY, role TEXT NOT NULL, token TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS certificates (id SERIAL PRIMARY KEY, issuer INT NOT NULL REFERENCES users, holder INT NOT NULL REFERENCES users,
    sha256 TEXT NOT NULL UNIQUE, revoked BOOLEAN NOT NULL DEFAULT false, issued_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS checks (id SERIAL PRIMARY KEY, certificate INT NOT NULL REFERENCES certificates, employer INT NOT NULL REFERENCES users,
    state TEXT NOT NULL DEFAULT 'requested', sha256 TEXT, scan BYTEA, score REAL, report TEXT, updated_at TIMESTAMPTZ NOT NULL DEFAULT now());
"""
pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=8, kwargs={"row_factory": dict_row}, open=True)
detector, jobs = Detector(), queue.Queue()


def run(query: str, *params) -> list:
    with pool.connection() as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else []


def worker() -> None:
    while (number := jobs.get()) is not None:
        verdict = detector.analyse(bytes(run("SELECT scan FROM checks WHERE id = %s", number)[0]["scan"]))
        run("UPDATE checks SET state = %s, score = %s, report = %s, updated_at = now() WHERE id = %s",
            "suspicious" if verdict.tampered else "clean", verdict.score_bps / 10_000, verdict.report(number, 1, ""), number)


@asynccontextmanager
async def lifespan(_):
    threading.Thread(target=worker, daemon=True).start()
    yield
    jobs.put(None)

run(SCHEMA)
app = FastAPI(title="Централізований варіант", lifespan=lifespan)


def user(role: str | None = None):
    def check(authorization: Annotated[str, Header()]):
        found = run("SELECT * FROM users WHERE token = %s", authorization.removeprefix("Bearer "))
        if not found or role and found[0]["role"] != role:
            raise HTTPException(403, "Немає доступу")
        return found[0]
    return check


def one(table: str, number: int) -> dict:
    found = run(f"SELECT * FROM {table} WHERE id = %s", number)
    if not found:
        raise HTTPException(404, "Не знайдено")
    return found[0]


@app.get("/model")
def model() -> dict:
    return detector.manifest["card"]


@app.post("/users/{role}")
def register(role: str) -> dict:
    return run("INSERT INTO users (role, token) VALUES (%s, %s) RETURNING id, token", role, secrets.token_hex(16))[0]


@app.post("/certificates")
def issue(holder: int, digest: str, issuer=Depends(user("institution"))) -> dict:
    return run("INSERT INTO certificates (issuer, holder, sha256) VALUES (%s, %s, %s) RETURNING id", issuer["id"], holder, digest)[0]


@app.post("/checks")
def create(certificate: int, employer=Depends(user("employer"))) -> dict:
    one("certificates", certificate)
    return run("INSERT INTO checks (certificate, employer) VALUES (%s, %s) RETURNING id", certificate, employer["id"])[0]


@app.post("/checks/{number}/consent")
def consent(number: int, holder=Depends(user("holder"))) -> dict:
    if one("certificates", one("checks", number)["certificate"])["holder"] != holder["id"]:
        raise HTTPException(403, "Лише власник")
    changed = run("UPDATE checks SET state = 'consented' WHERE id = %s AND state = 'requested' RETURNING id", number)
    if not changed:
        raise HTTPException(409, "Невідповідний стан")
    return changed[0]


@app.post("/checks/{number}/scan")
def scan(number: int, file: UploadFile, employer=Depends(user("employer"))) -> dict:
    check, content = one("checks", number), file.file.read()
    if check["employer"] != employer["id"] or check["state"] != "consented":
        raise HTTPException(409, "Невідповідний стан")
    check_image(content)
    digest = sha256(content)
    state = "verified" if one("certificates", check["certificate"])["sha256"] == digest else "analyzing"
    run("UPDATE checks SET state = %s, sha256 = %s, scan = %s, updated_at = now() WHERE id = %s", state, digest, content, number)
    if state == "analyzing":
        jobs.put(number)
    return {"state": state}


@app.get("/checks/{number}")
def status(number: int, _=Depends(user())) -> dict:
    check = one("checks", number)
    return {"state": check["state"], "score": check["score"], "report": check["report"]}
