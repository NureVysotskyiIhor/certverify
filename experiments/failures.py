"""Експеримент 10: поведінка при відмовах. Кожну відмову повторено 5 разів.

Вузол і база підключені через посередника, якого можна вимкнути. Перевіряється: чи не загублено подію, чи не записано
рішення двічі, що бачить користувач і скільки часу минає від відновлення до рішення.
"""
import os
import time
from collections import Counter

import httpx

from common import FORGED, ORIGINAL, Account, Lab, Proxy, Server, State, database, local_account, oracle_key, reset_database, save, summary, unique

REPEATS, OUTAGE = 5, 20
RPC_PORT, DB_PORT = 8600, 5500


class Failures:
    def __init__(self, lab, server, rpc, db):
        self.lab, self.server, self.rpc, self.db, self.accounts = lab, server, rpc, db, 0
        self.http = httpx.Client(base_url=server.url, timeout=60)
        self.token = lab.issue(unique(ORIGINAL, 0))
        self.oracle = Account.from_key(oracle_key()).address

    def prepare(self) -> tuple:
        """Запит зі згодою і завантаженим сканом: лишилося подати хеш."""
        self.accounts += 1
        account = local_account(7000 + self.accounts)
        self.lab.rpc("hardhat_setBalance", account.address, hex(10 ** 19))
        number, content = self.lab.request(self.token, account), unique(FORGED, self.accounts)
        self.http.post(f"/requests/{number}/scan", headers=self.lab.headers(account, "завантажити скан", number),
                       files={"file": ("s.jpg", content, "image/jpeg")}).raise_for_status()
        return number, content, account

    def answer(self, path: str) -> str:
        try:
            response = self.http.get(path)
            return f"{response.status_code}"
        except httpx.HTTPError as error:
            return type(error).__name__

    def verdicts(self, number: int) -> int:
        return len(self.lab.journal.events.VerdictSubmitted.get_logs(from_block=self.lab.settings.start_block, argument_filters={"requestId": number}))

    def finish(self, number: int, since: float, seen: str) -> dict:
        self.lab.wait_state(number, timeout=200)
        recovery = time.perf_counter() - since
        time.sleep(6)  # ще один цикл оракула: другого рішення бути не повинно
        with database() as connection:
            job = connection.execute("SELECT attempts, status FROM oracle_jobs WHERE request_id = %s", (number,)).fetchone()
        return {"recovery": recovery, "verdicts": self.verdicts(number), "attempts": job[0], "status": job[1], "seen": seen}

    def node(self) -> dict:
        """Вузол Ethereum недоступний 20 с"""
        number, content, account = self.prepare()
        self.rpc.switch(False)
        self.lab.submit(number, content, account)
        time.sleep(OUTAGE)
        seen = f"/health {self.answer('/health')}, стан запиту {self.answer(f'/requests/{number}/status')}"
        self.rpc.switch(True)
        return self.finish(number, time.perf_counter(), seen)

    def storage(self) -> dict:
        """База даних недоступна 20 с"""
        number, content, account = self.prepare()
        self.db.switch(False)
        self.lab.submit(number, content, account)
        time.sleep(OUTAGE)
        seen = f"/health {self.answer('/health')}"
        self.db.switch(True)
        return self.finish(number, time.perf_counter(), seen)

    def crash(self) -> dict:
        """Сервер з оракулом аварійно зупинено під час аналізу"""
        number, content, account = self.prepare()
        self.lab.submit(number, content, account)
        with database() as connection:
            while not connection.execute("SELECT 1 FROM oracle_jobs WHERE request_id = %s", (number,)).fetchone():
                time.sleep(0.005)
        time.sleep(0.2)
        self.server.kill()
        seen, state = self.answer("/health"), self.lab.state(number).name
        since = time.perf_counter()
        self.server.start()
        return self.finish(number, since, f"сервер: {seen}, стан у ланцюгу {state}")

    def money(self) -> dict:
        """В оракула закінчилися гроші на газ"""
        number, content, account = self.prepare()
        self.lab.rpc("hardhat_setBalance", self.oracle, "0x0")
        self.lab.submit(number, content, account)
        with database() as connection:
            while not (row := connection.execute("SELECT error FROM oracle_jobs WHERE request_id = %s AND attempts > 0", (number,)).fetchone()):
                time.sleep(0.1)
        self.lab.rpc("hardhat_setBalance", self.oracle, hex(10 ** 20))
        return self.finish(number, time.perf_counter(), f"помилка у /status: {row[0][:90]}")

    def rejected(self) -> dict:
        """Контракт відхилив транзакцію користувача"""
        number, content, account = self.prepare()
        try:
            self.lab.submit(number, content, self.lab.stranger)
            seen = "транзакція пройшла"
        except Exception as error:
            seen = type(error).__name__
        assert self.lab.state(number) == State.CONSENTED
        since = time.perf_counter()
        self.lab.submit(number, content, account)
        return self.finish(number, since, f"{seen}, запит лишився у стані CONSENTED")


def main() -> None:
    lab, rows = Lab(), []
    reset_database()
    target = int(os.environ["DATABASE_URL"].rsplit(":", 1)[1].split("/")[0])
    rpc, db = Proxy(RPC_PORT, 8545), Proxy(DB_PORT, target)
    with Server(RPC_URL=f"http://127.0.0.1:{RPC_PORT}", DATABASE_URL=os.environ["DATABASE_URL"].replace(f":{target}/", f":{DB_PORT}/")) as server:
        stand = Failures(lab, server, rpc, db)
        lab.rpc("hardhat_setBalance", stand.oracle, hex(10 ** 20))
        for method in (stand.node, stand.storage, stand.crash, stand.money, stand.rejected):
            found = [method() for _ in range(REPEATS)]
            rows.append({"title": method.__doc__, "repeats": REPEATS, "recovery": summary([r["recovery"] for r in found]),
                         "verdicts": [r["verdicts"] for r in found], "attempts": [r["attempts"] for r in found],
                         "statuses": dict(Counter(r["status"] for r in found)), "seen": found[0]["seen"]})
            print(rows[-1], flush=True)
    save("failures", rows)


if __name__ == "__main__":
    main()
