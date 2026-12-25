"""Доступ до контрактів: стан запитів, події та надсилання рішення."""
import json
from dataclasses import dataclass
from enum import IntEnum

from web3 import Web3
from web3.exceptions import ContractCustomError, ContractLogicError

from .config import ROOT, Settings

ABI = ROOT / "contracts" / "abi"
LOG_RANGE = 5_000  # публічні вузли обмежують кількість блоків в одному запиті


class State(IntEnum):
    NONE, REQUESTED, CONSENTED, DECLINED, VERIFIED, REVOKED, ANALYZING, CLEAN, SUSPICIOUS, EXPIRED = range(10)


@dataclass(frozen=True)
class Request:
    employer: str
    holder: str
    state: State
    score_bps: int
    model_version: int
    token_id: int
    scan_hash: str
    report_hash: str


class Rejected(Exception):
    """Контракт відхилив рішення: повторювати той самий виклик немає сенсу."""


class Chain:
    def __init__(self, settings: Settings):
        self.web3 = Web3(Web3.HTTPProvider(settings.rpc_url, request_kwargs={"timeout": 20}))
        self.chain_id, self.start_block = settings.chain_id, settings.start_block
        contract = lambda address, name: self.web3.eth.contract(address, abi=json.loads((ABI / f"{name}.json").read_text()))
        self.journal = contract(settings.journal, "VerificationJournal")
        self.certificates = contract(settings.certificates, "CertificateToken")
        self.fees = {"gasPrice": settings.gas_price} if settings.gas_price else {}
        self.holders: dict[int, str] = {}
        self.account = self.web3.eth.account.from_key(settings.oracle_key) if settings.oracle_key else None

    def request(self, request_id: int) -> Request | None:
        employer, _, state, score, version, token, scan, report = self.journal.functions.getRequest(request_id).call()
        if state == State.NONE:
            return None
        holder = self._holder(token)
        return Request(employer, holder, State(state), score, version, token, Web3.to_hex(scan), Web3.to_hex(report))

    def _holder(self, token_id: int) -> str:
        """Сертифікат не можна передати, тому власник не змінюється і його досить прочитати один раз."""
        if token_id not in self.holders:
            if len(self.holders) >= 10_000:
                self.holders.clear()
            self.holders[token_id] = self.certificates.functions.ownerOf(token_id).call()
        return self.holders[token_id]

    def certificate_hash(self, token_id: int) -> str:
        return Web3.to_hex(self.certificates.functions.certificateOf(token_id).call()[3])

    def model_version(self, model_hash: str) -> int | None:
        """Номер активної версії з таким хешем. Нові версії переглядаються першими."""
        for version in range(self.journal.functions.modelCount().call(), 0, -1):
            _, active, registered, _ = self.journal.functions.getModel(version).call()
            if active and Web3.to_hex(registered) == model_hash:
                return version
        return None

    def latest_block(self) -> int:
        return self.web3.eth.block_number

    def scans(self, first: int, last: int) -> list:
        """Події ScanSubmitted: номер запиту, хеш скана, транзакція."""
        found = []
        for start in range(first, last + 1, LOG_RANGE):
            for log in self.journal.events.ScanSubmitted.get_logs(from_block=start, to_block=min(start + LOG_RANGE - 1, last)):
                found.append((log["args"]["requestId"], Web3.to_hex(log["args"]["scanHash"]), Web3.to_hex(log["transactionHash"])))
        return found

    def send_verdict(self, request_id: int, tampered: bool, score_bps: int, version: int, scan_hash: str, report_hash: str) -> str:
        call = self.journal.functions.submitVerdict(request_id, tampered, score_bps, version, scan_hash, report_hash)
        try:
            transaction = call.build_transaction({
                "from": self.account.address, "chainId": self.chain_id, **self.fees,
                "nonce": self.web3.eth.get_transaction_count(self.account.address, "pending")})
        except (ContractCustomError, ContractLogicError) as error:
            raise Rejected(str(error)) from error
        signed = self.account.sign_transaction(transaction)
        return Web3.to_hex(self.web3.eth.send_raw_transaction(signed.raw_transaction))

    def wait(self, tx: str) -> bool:
        return self.web3.eth.wait_for_transaction_receipt(tx, timeout=180)["status"] == 1
