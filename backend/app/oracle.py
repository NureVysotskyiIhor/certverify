"""Сервіс-оракул: подія ScanSubmitted → перевірка файлу → модель → звіт → рішення в контракт.

Надійність:
- номер останнього блоку і черга лежать у базі, тому після перезапуску нічого не губиться;
- одна подія – один рядок черги, а контракт приймає рішення лише у стані Analyzing, тому двічі воно не запишеться;
- тимчасові збої повторюються з паузою, що подвоюється: 5, 10, 20 секунд і так далі до 10 хвилин.
"""
import logging
import threading

from .chain import Chain, Rejected, State
from .detector import Detector
from .storage import IntegrityError, Storage

log = logging.getLogger("oracle")
MAX_DELAY = 600


class Oracle:
    def __init__(self, chain: Chain, storage: Storage, detector: Detector, interval: float = 5):
        self.chain, self.storage, self.detector, self.interval = chain, storage, detector, interval
        self.stopped = threading.Event()

    def note(self, action: str, request_id: int | None = None, detail: str = "") -> None:
        log.info("%s, запит %s: %s", action, request_id, detail)
        self.storage.log("oracle", action, request_id, detail)

    def collect(self) -> int:
        """Додає нові події до черги."""
        known = self.storage.cursor(self.chain.journal.address)
        first = self.chain.start_block if known is None else known + 1
        last = self.chain.latest_block()
        if last < first:
            return 0
        events = self.chain.scans(first, last)
        self.storage.enqueue(self.chain.journal.address, events, last)
        for request_id, scan_hash, _ in events:
            self.note("подія ScanSubmitted", request_id, scan_hash)
        return len(events)

    def process(self, job: dict) -> None:
        request_id = job["request_id"]
        try:
            request = self.chain.request(request_id)
            if request.state != State.ANALYZING:
                # Рішення вже є: або його записав цей самий сервіс до перезапуску, або строк минув
                done = request.state in (State.CLEAN, State.SUSPICIOUS)
                self.storage.finish_job(request_id, "done" if done else "skipped", None if done else f"стан {request.state.name}")
                return self.note("рішення вже записано" if done else "пропущено", request_id, request.state.name)
            version = self.chain.model_version(self.detector.model_hash)
            if version is None:
                raise RuntimeError("Цю модель не зареєстровано в контракті або її вимкнено")
            scan = self.storage.get_scan(request_id, request.scan_hash)
            verdict = self.detector.analyse(scan)
            report_hash = self.storage.put_report(request_id, verdict.report(request_id, version, request.scan_hash))
            tx = self.chain.send_verdict(request_id, verdict.tampered, verdict.score_bps, version, request.scan_hash, report_hash)
            self.storage.sent_job(request_id, tx)
            if not self.chain.wait(tx):
                raise RuntimeError(f"Транзакцію {tx} відхилено")
            self.storage.finish_job(request_id, "done")
            self.note("рішення записано", request_id, f"{verdict.score_bps / 100} %, {tx}")
        except (IntegrityError, Rejected, ValueError) as error:
            # Файл підмінено, зіпсовано або контракт відмовив: повтор не допоможе
            self.storage.finish_job(request_id, "failed", str(error))
            self.note("помилка", request_id, str(error))
        except Exception as error:  # мережа, вузол, база: спробуємо пізніше
            delay = min(self.interval * 2 ** job["attempts"], MAX_DELAY)
            self.storage.retry_job(request_id, repr(error), delay)
            self.note("повтор пізніше", request_id, f"спроба {job['attempts'] + 1}, через {delay:.0f} с: {error!r}")

    def step(self) -> int:
        self.collect()
        jobs = self.storage.due_jobs()
        for job in jobs:
            self.process(job)
        removed = self.storage.delete_expired()
        if removed:
            self.note("видалено прострочені скани", detail=str(removed))
        return len(jobs)

    def run(self) -> None:
        self.note("запуск", detail=f"адреса {self.chain.account.address}")
        failures = 0
        while not self.stopped.is_set():
            try:
                self.step()
                failures = 0
            except Exception as error:  # недоступний вузол або база не зупиняє сервіс
                failures += 1
                log.warning("Збій циклу (%s підряд): %r", failures, error)
            self.stopped.wait(min(self.interval * 2 ** min(failures, 7), MAX_DELAY))
