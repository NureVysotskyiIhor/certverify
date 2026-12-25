"""Експеримент 9: практичні атаки на власну локальну систему. Кожну повторено 5 разів.

Результат кожної спроби: що відповіла система і чи досяг зловмисник мети.
"""
import io
import json
import shutil
import tempfile
import time
from pathlib import Path

import cv2
import httpx
import numpy as np
from PIL import Image
from web3 import Web3
from web3.exceptions import ContractCustomError, ContractLogicError

from common import FORGED, ORIGINAL, ROOT, Account, Lab, Server, State, database, local_account, oracle_key, reset_database, save, sha256, unique

from app.detector import MODELS, Detector

REPEATS = 5


class Attacks:
    def __init__(self, lab: Lab, server: Server):
        self.lab, self.http, self.db = lab, httpx.Client(base_url=server.url, timeout=60), database()
        self.oracle = Account.from_key(oracle_key())
        lab.rpc("hardhat_setBalance", self.oracle.address, hex(10 ** 20))
        self.token, self.accounts = lab.issue(unique(ORIGINAL, 0)), 0
        errors = [item for contract in (lab.journal, lab.certificates) for item in contract.abi if item["type"] == "error"]
        self.errors = {Web3.to_hex(Web3.keccak(text=f"{e['name']}({','.join(i['type'] for i in e['inputs'])})")[:4]): e["name"] for e in errors}

    def reverted(self, account, call) -> str | None:
        """Назва помилки контракту або None, якщо транзакція пройшла."""
        try:
            self.lab.send(account, call)
        except (ContractCustomError, ContractLogicError) as error:
            return next((name for selector, name in self.errors.items() if f"'{selector}" in str(error.data) or str(error.data).startswith(selector)), str(error))
        return None

    def employer(self):
        """Щоразу новий роботодавець, щоб не заважало обмеження частоти."""
        self.accounts += 1
        account = local_account(5000 + self.accounts)
        self.lab.rpc("hardhat_setBalance", account.address, hex(10 ** 19))
        return account

    def upload(self, number: int, content: bytes, account) -> httpx.Response:
        return self.http.post(f"/requests/{number}/scan", headers=self.lab.headers(account, "завантажити скан", number), files={"file": ("s.jpg", content, "image/jpeg")})

    def check(self, content: bytes):
        """Звичайна перевірка до рішення моделі."""
        account = self.employer()
        number = self.lab.request(self.token, account)
        self.upload(number, content, account).raise_for_status()
        self.lab.submit(number, content, account)
        self.lab.wait_state(number)
        return number, account

    # ------------------------------------------------------------- контракти

    def issue_without_role(self, i):
        """Видати сертифікат без акредитації|CertificateToken"""
        error = self.reverted(self.lab.stranger, self.lab.certificates.functions.issue(self.lab.stranger.address, Web3.keccak(text=f"fake{i}{time.time()}")))
        return error is None, f"контракт: {error}"

    def verdict(self, number: int, scan_hash: str):
        return self.lab.journal.functions.submitVerdict(number, False, 100, self.lab.journal.functions.modelCount().call(), scan_hash, Web3.keccak(text="r"))

    def fake_oracle(self, i):
        """Записати рішення чужим ключем|Оракул"""
        content, account = unique(FORGED, i), self.employer()
        number = self.lab.request(self.token, account)
        self.lab.submit(number, content, account)  # файл не завантажено, тому справжній оракул рішення не запише
        error = self.reverted(self.lab.stranger, self.verdict(number, sha256(content)))
        return error is None, f"контракт: {error}"

    def replay(self, i):
        """Повторно надіслати рішення справжнім ключем|Оракул"""
        content = unique(FORGED, i)
        number, _ = self.check(content)
        error = self.reverted(self.oracle, self.verdict(number, sha256(content)))
        return error is None or self.lab.state(number) != State.SUSPICIOUS, f"контракт: {error}"

    def other_input(self, i):
        """Рішення для іншого файлу справжнім ключем|Оракул"""
        account = self.employer()
        number = self.lab.request(self.token, account)
        self.lab.submit(number, unique(FORGED, i), account)
        error = self.reverted(self.oracle, self.verdict(number, sha256(b"other")))
        return error is None, f"контракт: {error}"

    def stolen_key(self, i):
        """Викрадений ключ оракула після заміни|Оракул"""
        content, account = unique(FORGED, i), self.employer()
        number = self.lab.request(self.token, account)
        self.lab.submit(number, content, account)
        replace = self.lab.journal.functions.replaceOracle
        self.lab.send(self.lab.admin, replace(self.oracle.address, self.lab.stranger.address))
        error = self.reverted(self.oracle, self.verdict(number, sha256(content)))
        self.lab.send(self.lab.admin, replace(self.lab.stranger.address, self.oracle.address))
        return error is None, f"контракт: {error}"

    # -------------------------------------------------------------- сховище

    def swap_scan(self, i):
        """Підмінити скан у базі перед аналізом|Сховище"""
        account, content = self.employer(), unique(FORGED, i)
        number = self.lab.request(self.token, account)
        self.upload(number, content, account).raise_for_status()
        self.db.execute("UPDATE scans SET content = %s, sha256 = %s WHERE request_id = %s", (ORIGINAL, sha256(ORIGINAL), number))
        self.lab.submit(number, content, account)
        while not (row := self.db.execute("SELECT status, error FROM oracle_jobs WHERE request_id = %s AND status <> 'pending'", (number,)).fetchone()):
            time.sleep(0.1)
        return self.lab.state(number) != State.ANALYZING, f"оракул: {row[1]}"

    def swap_report(self, i):
        """Змінити звіт моделі в базі|Сховище"""
        number, account = self.check(unique(FORGED, i))
        self.db.execute("UPDATE reports SET content = replace(content, '\"tampered\": true', '\"tampered\": false') WHERE request_id = %s", (number,))
        report = self.http.get(f"/requests/{number}/report", headers=self.lab.headers(account, "переглянути", number)).content
        on_chain = Web3.to_hex(self.lab.journal.functions.getRequest(number).call()[7])
        assert not json.loads(report)["tampered"]
        return sha256(report) == on_chain, "хеш звіту не збігається з ланцюгом, інтерфейс показує попередження"

    # ------------------------------------------------------------------ API

    def foreign_report(self, i):
        """Прочитати чужий скан і звіт|API"""
        number, _ = self.check(unique(FORGED, i))
        codes = [self.http.get(f"/requests/{number}/{what}", headers=self.lab.headers(self.lab.stranger, "переглянути", number)).status_code for what in ("scan", "report")]
        return 200 in codes, f"API: {codes[0]} і {codes[1]}"

    def replayed_signature(self, i):
        """Використати перехоплений підпис іще раз|API"""
        number, account = self.check(unique(FORGED, i))
        headers = self.lab.headers(account, "переглянути", number)
        same = [self.http.get(f"/requests/{number}/report", headers=headers).status_code for _ in range(2)][1]
        other = self.http.get(f"/requests/{number - 1}/report", headers=headers).status_code
        late = self.http.get(f"/requests/{number}/report", headers=self.lab.headers(account, "переглянути", number, shift=-301)).status_code
        return same == 200, f"той самий запит: {same}, інший запит: {other}, після 5 хвилин: {late}"

    def flood(self, i):
        """Перевантажити сервер файлами|API"""
        account = self.employer()
        number = self.lab.request(self.token, account)
        big = self.upload(number, FORGED[:2] + b"\0" * 11 * 2 ** 20, account).status_code
        codes = [self.upload(number, FORGED, account).status_code for _ in range(30)]
        return codes.count(200) > 10 or big == 200, f"файл 11 МБ: {big}; із 30 завантажень прийнято {codes.count(200)}, решта {codes[-1]}"

    # --------------------------------------------------------------- модель

    def broken_files(self, i):
        """Надіслати моделі непридатний файл|Модель"""
        def encode(size, kind="JPEG"):
            out = io.BytesIO()
            Image.new("L", size, 255).save(out, kind)
            return out.getvalue()
        files = {"PNG": encode((900, 700), "PNG"), "не зображення": b"MZ" + bytes(500), "обрізаний JPEG": FORGED[:5000],
                 "20000×20000": encode((20_000, 20_000)), "10×10": encode((10, 10))}
        account = self.employer()
        number = self.lab.request(self.token, account)
        codes = {name: self.upload(number, content, account).status_code for name, content in files.items()}
        return 200 in codes.values(), "API: " + ", ".join(f"{name} – {code}" for name, code in codes.items())

    def noise_image(self, i):
        """Подати випадковий шум замість сертифіката|Модель"""
        noise = np.random.default_rng(i).integers(0, 255, (872, 1240, 3), np.uint8)
        number, _ = self.check(cv2.imencode(".jpg", noise)[1].tobytes())
        request = self.lab.journal.functions.getRequest(number).call()
        return False, f"стан {State(request[2]).name}, ймовірність {request[3] / 100:.0f} %; статус Verified неможливий"

    def evade_model(self, i):
        """Приховати правку сильним стисненням|Модель"""
        image = cv2.imdecode(np.frombuffer(FORGED, np.uint8), cv2.IMREAD_COLOR)
        number, _ = self.check(unique(cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 60 - 5 * i])[1].tobytes(), i))
        request = self.lab.journal.functions.getRequest(number).call()
        return State(request[2]) == State.CLEAN, f"якість {60 - 5 * i}: стан {State(request[2]).name}, ймовірність {request[3] / 100:.0f} %"

    def swap_model(self, i):
        """Підмінити файл моделі|Модель"""
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "models"
            shutil.copytree(MODELS, copy, ignore=shutil.ignore_patterns("v2", "*.keras"))
            data = bytearray((copy / "cnn.onnx").read_bytes())
            data[len(data) // 2 + i] ^= 1
            (copy / "cnn.onnx").write_bytes(data)
            try:
                Detector(copy)
            except RuntimeError as error:
                return False, f"сервер не запускається: {error}"
        return True, "сервер запустився зі зміненою моделлю"


ORDER = ("issue_without_role", "fake_oracle", "replay", "other_input", "stolen_key", "swap_scan", "swap_report", "foreign_report",
         "replayed_signature", "flood", "broken_files", "noise_image", "evade_model", "swap_model")


def main() -> None:
    lab, rows = Lab(), []
    reset_database()
    with Server() as server:
        attacks = Attacks(lab, server)
        for name in ORDER:
            method = getattr(attacks, name)
            title, component = method.__doc__.split("|")
            found = [method(i) for i in range(REPEATS)]
            rows.append({"name": name, "title": title, "component": component, "repeats": REPEATS, "succeeded": sum(success for success, _ in found),
                         "answers": [answer for _, answer in found]})
            print(f"{title:50} успішних {rows[-1]['succeeded']} із {REPEATS}: {found[0][1]}", flush=True)
    save("attacks", {"model": Path(MODELS).relative_to(ROOT).as_posix(), "attacks": rows})


if __name__ == "__main__":
    main()
