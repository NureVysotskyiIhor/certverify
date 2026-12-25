"""Позаланцюгове сховище: скани, звіти, черга оракула, журнал операцій."""
import hashlib

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import ROOT

SCHEMA = ROOT / "db" / "schema.sql"


class IntegrityError(Exception):
    """Файлу немає або його хеш не збігається із записаним у ланцюгу."""


def sha256(data: bytes) -> str:
    return "0x" + hashlib.sha256(data).hexdigest()


class Storage:
    def __init__(self, url: str, retention_days: int = 30):
        # check перевіряє з'єднання перед видачею: після збою бази розірвані з'єднання одразу замінюються новими
        self.pool = ConnectionPool(url, min_size=1, max_size=8, kwargs={"row_factory": dict_row}, open=True, timeout=10,
                                   check=ConnectionPool.check_connection)
        self.retention_days = retention_days
        self.run(SCHEMA.read_text(encoding="utf8"))

    def run(self, query: str, params=None) -> list:
        with self.pool.connection() as connection:
            cursor = connection.execute(query, params)
            return cursor.fetchall() if cursor.description else []

    def close(self) -> None:
        self.pool.close()

    # -------------------------------------------------------- Скани і звіти

    def put_scan(self, request_id: int, content: bytes) -> str:
        digest = sha256(content)
        self.run("""INSERT INTO scans (request_id, sha256, content, delete_after)
                    VALUES (%s, %s, %s, now() + make_interval(days => %s))
                    ON CONFLICT (request_id) DO UPDATE SET sha256 = EXCLUDED.sha256, content = EXCLUDED.content,
                        received_at = now(), delete_after = EXCLUDED.delete_after""",
                 (request_id, digest, content, self.retention_days))
        return digest

    def get_scan(self, request_id: int, hash_on_chain: str) -> bytes:
        """Скан віддається лише тоді, коли його хеш збігається із записаним у ланцюгу."""
        rows = self.run("SELECT content FROM scans WHERE request_id = %s", (request_id,))
        if not rows:
            raise IntegrityError("Скана немає у сховищі: його ще не завантажено або строк зберігання минув")
        content = bytes(rows[0]["content"])
        if sha256(content) != hash_on_chain:
            raise IntegrityError("Скан у сховищі не збігається з хешем у ланцюгу")
        return content

    def put_report(self, request_id: int, content: str) -> str:
        digest = sha256(content.encode())
        self.run("""INSERT INTO reports (request_id, sha256, content) VALUES (%s, %s, %s)
                    ON CONFLICT (request_id) DO UPDATE SET sha256 = EXCLUDED.sha256, content = EXCLUDED.content""",
                 (request_id, digest, content))
        return digest

    def get_report(self, request_id: int) -> str | None:
        """Текст звіту без змін: хеш рахує і звіряє сам інтерфейс."""
        rows = self.run("SELECT content FROM reports WHERE request_id = %s", (request_id,))
        return rows[0]["content"] if rows else None

    def delete_expired(self) -> int:
        return len(self.run("DELETE FROM scans WHERE delete_after < now() RETURNING request_id"))

    # ------------------------------------------------------- Черга оракула

    def cursor(self, journal: str) -> int | None:
        rows = self.run("SELECT block FROM oracle_cursor WHERE journal = %s", (journal,))
        return rows[0]["block"] if rows else None

    def enqueue(self, journal: str, events: list, block: int) -> None:
        """Нові події та номер блоку записуються однією транзакцією, тому подія не загубиться і не подвоїться."""
        with self.pool.connection() as connection:
            for request_id, scan_hash, tx in events:
                connection.execute("""INSERT INTO oracle_jobs (request_id, scan_hash, event_tx) VALUES (%s, %s, %s)
                                      ON CONFLICT (request_id) DO NOTHING""", (request_id, scan_hash, tx))
            connection.execute("""INSERT INTO oracle_cursor (journal, block) VALUES (%s, %s)
                                  ON CONFLICT (journal) DO UPDATE SET block = EXCLUDED.block""", (journal, block))

    def due_jobs(self) -> list:
        return self.run("SELECT * FROM oracle_jobs WHERE status = 'pending' AND next_attempt <= now() ORDER BY request_id")

    def finish_job(self, request_id: int, status: str, error: str | None = None) -> None:
        self.run("UPDATE oracle_jobs SET status = %s, error = %s, updated_at = now() WHERE request_id = %s", (status, error, request_id))

    def sent_job(self, request_id: int, tx: str) -> None:
        self.run("UPDATE oracle_jobs SET verdict_tx = %s, updated_at = now() WHERE request_id = %s", (tx, request_id))

    def retry_job(self, request_id: int, error: str, delay: float) -> None:
        self.run("""UPDATE oracle_jobs SET attempts = attempts + 1, error = %s, updated_at = now(),
                    next_attempt = now() + make_interval(secs => %s) WHERE request_id = %s""", (error, delay, request_id))

    def job(self, request_id: int) -> dict | None:
        rows = self.run("SELECT * FROM oracle_jobs WHERE request_id = %s", (request_id,))
        return rows[0] if rows else None

    def log(self, source: str, action: str, request_id: int | None = None, detail: str = "") -> None:
        self.run("INSERT INTO operations (source, action, request_id, detail) VALUES (%s, %s, %s, %s)", (source, action, request_id, detail[:500]))
