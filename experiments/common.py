"""Спільне для стендів: доступ до локальної мережі та бази, акаунти, підписи, запуск сервера, обробка чисел.

Перед запуском: у каталозі contracts виконані `npm run node`, `deploy:local`, `model:local`, `oracle:setup:local`,
працює PostgreSQL. Адреса бази – у змінній DATABASE_URL.
"""
import json
import os
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "experiments" / "results"
SAMPLES = ROOT / "contracts" / "samples"
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:5432/certverify_lab")
os.environ.setdefault("NETWORK", "localhost")
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "ml" / "src")]

import psycopg  # noqa: E402
from eth_account import Account  # noqa: E402
from eth_account.messages import encode_defunct  # noqa: E402
from web3 import Web3  # noqa: E402

from app import auth  # noqa: E402
from app.chain import ABI, State  # noqa: E402
from app.config import load  # noqa: E402

Account.enable_unaudited_hdwallet_features()
MNEMONIC = "test test test test test test test test test test test junk"  # відомі всім тестові акаунти Hardhat
ORIGINAL, FORGED = ((SAMPLES / f"test_{name}.jpg").read_bytes() for name in ("original", "name_replace"))


def local_account(index: int):
    return Account.from_mnemonic(MNEMONIC, account_path=f"m/44'/60'/0'/0/{index}")


def oracle_key() -> str:
    """Ключ тестового оракула з .env: його записує npm run oracle:setup:local."""
    for line in (ROOT / ".env").read_text(encoding="utf8").splitlines():
        if line.startswith("ORACLE_PRIVATE_KEY="):
            return line.split("=", 1)[1]
    raise RuntimeError("Немає ключа оракула: виконайте npm run oracle:setup:local")


def sha256(content: bytes) -> str:
    import hashlib
    return "0x" + hashlib.sha256(content).hexdigest()


def unique(content: bytes, number: int) -> bytes:
    """Той самий скан з іншим хешем: перед маркером кінця JPEG додано коментар."""
    comment = f"{number}-{time.time_ns()}".encode()
    return content[:2] + b"\xff\xfe" + (len(comment) + 2).to_bytes(2, "big") + comment + content[2:]


class Lab:
    """Локальна мережа з готовими ролями: адміністратор, заклад, власник, роботодавець."""

    def __init__(self, rpc: str = "http://127.0.0.1:8545"):
        self.settings = load()
        self.web3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 60}))
        contract = lambda address, name: self.web3.eth.contract(address, abi=json.loads((ABI / f"{name}.json").read_text()))
        self.journal = contract(self.settings.journal, "VerificationJournal")
        self.certificates = contract(self.settings.certificates, "CertificateToken")
        self.registry = contract(self.certificates.functions.registry().call(), "InstitutionRegistry")
        self.admin, self.institution, self.holder, self.employer, self.stranger = (local_account(i) for i in range(5))
        self.rpc("hardhat_setBalance", Account.from_key(oracle_key()).address, hex(10 ** 20))  # серії довгі, запасу газу має вистачити
        if not self.registry.functions.isAccredited(self.institution.address).call():
            until = self.web3.eth.get_block("latest")["timestamp"] + 365 * 86_400
            self.send(self.admin, self.registry.functions.accredit(self.institution.address, until, Web3.keccak(text="profile")))

    def rpc(self, method: str, *params):
        return self.web3.provider.make_request(method, list(params))

    def send(self, account, call):
        """Підписує, надсилає і чекає на блок. Відмова контракту стає винятком."""
        tx = call.build_transaction({"from": account.address, "nonce": self.web3.eth.get_transaction_count(account.address, "pending")})
        digest = self.web3.eth.send_raw_transaction(account.sign_transaction(tx).raw_transaction)
        return self.web3.eth.wait_for_transaction_receipt(digest, timeout=120, poll_latency=0.02)

    def issue(self, content: bytes) -> int:
        self.send(self.institution, self.certificates.functions.issue(self.holder.address, sha256(content)))
        return self.certificates.functions.tokenByScan(sha256(content)).call()

    def request(self, token: int, employer=None, consent: bool = True) -> int:
        receipt = self.send(employer or self.employer, self.journal.functions.createRequest(token, Web3.keccak(text="purpose")))
        number = self.journal.events.RequestCreated().process_receipt(receipt)[0]["args"]["requestId"]
        if consent:
            self.send(self.holder, self.journal.functions.giveConsent(number))
        return number

    def submit(self, number: int, content: bytes, employer=None):
        return self.send(employer or self.employer, self.journal.functions.submitScan(number, sha256(content)))

    def state(self, number: int) -> State:
        return State(self.journal.functions.getRequest(number).call()[2])

    def headers(self, account, action: str, number: int, shift: int = 0) -> dict:
        moment = int(time.time()) + shift
        text = auth.message(action, number, moment, self.settings.chain_id, self.settings.journal)
        return {"X-Timestamp": str(moment), "X-Signature": account.sign_message(encode_defunct(text=text)).signature.to_0x_hex()}

    def wait_state(self, number: int, states=(State.CLEAN, State.SUSPICIOUS), timeout: float = 120, step: float = 0.05) -> float:
        start = time.perf_counter()
        while self.state(number) not in states:
            if time.perf_counter() - start > timeout:
                raise TimeoutError(f"запит {number} у стані {self.state(number).name}")
            time.sleep(step)
        return time.perf_counter() - start


class Proxy:
    """Посередник між сервером і вузлом чи базою. Дає змогу «вимкнути» їх, не зупиняючи."""

    def __init__(self, port: int, target: int):
        self.target, self.online, self.links = target, True, []
        self.listener = socket.create_server(("127.0.0.1", port), backlog=128)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            client, _ = self.listener.accept()
            if not self.online:
                client.close()
                continue
            server = socket.create_connection(("127.0.0.1", self.target))
            self.links += [client, server]
            for source, sink in ((client, server), (server, client)):
                threading.Thread(target=self._pump, args=(source, sink), daemon=True).start()

    @staticmethod
    def _pump(source, sink) -> None:
        try:
            while data := source.recv(65536):
                sink.sendall(data)
        except OSError:
            pass
        for link in (source, sink):
            try:
                link.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def switch(self, online: bool) -> None:
        self.online = online
        if not online:
            for link in self.links:
                try:
                    link.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self.links.clear()


class Server:
    """Окрема копія сервера з оракулом на своєму порту."""

    def __init__(self, port: int = 8100, app: str = "app.main:app", folder: Path = ROOT / "backend", **env):
        self.port, self.url = port, f"http://127.0.0.1:{port}"
        self.command = [sys.executable, "-m", "uvicorn", app, "--port", str(port), "--log-level", "warning"]
        self.folder, self.env = folder, {**os.environ, "ORACLE_PRIVATE_KEY": oracle_key(), **env}
        self.log = open(RESULTS.parent / f"server-{port}.log", "ab")
        self.start()

    def start(self) -> None:
        self.process = subprocess.Popen(self.command, cwd=self.folder, env=self.env, stdout=self.log, stderr=self.log)
        for _ in range(600):
            try:
                urllib.request.urlopen(f"{self.url}/model", timeout=2)
                return
            except OSError:
                if self.process.poll() is not None:
                    raise RuntimeError(f"сервер не запустився, див. {self.log.name}")
                time.sleep(0.1)
        raise TimeoutError("сервер не відповідає")

    def kill(self) -> None:
        """Миттєва зупинка, як під час вимкнення живлення."""
        self.process.kill()
        self.process.wait()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.process.terminate()
        self.process.wait()


def reset_database() -> None:
    """Порожня база для стенда. Робочу базу не чіпає."""
    url = os.environ["DATABASE_URL"]
    server, name = url.rsplit("/", 1)
    if not name.endswith("_lab"):
        raise RuntimeError("Для експериментів потрібна окрема база, назва якої закінчується на _lab")
    with psycopg.connect(f"{server}/postgres", autocommit=True) as connection:
        connection.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        connection.execute(f'CREATE DATABASE "{name}"')


def database():
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)


def summary(values) -> dict:
    """Медіана, квартилі, 95-й перцентиль, межі."""
    values = sorted(values)
    at = lambda share: values[min(len(values) - 1, round(share * (len(values) - 1)))]
    return {"n": len(values), "mean": statistics.fmean(values), "median": statistics.median(values), "q1": at(0.25), "q3": at(0.75),
            "p95": at(0.95), "min": values[0], "max": values[-1]}


def save(name: str, data) -> None:
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf8")
    print("збережено", RESULTS / f"{name}.json")


def read(name: str):
    return json.loads((RESULTS / f"{name}.json").read_text(encoding="utf8"))
