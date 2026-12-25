"""Доступ за підписом гаманця. Паролів немає: користувач підписує текст із номером запиту, дією та часом."""
import time

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi import HTTPException

VALID_SECONDS = 300


def message(action: str, request_id: int, timestamp: int, chain_id: int, journal: str) -> str:
    """Мережа і контракт у тексті не дають використати підпис в іншій копії системи."""
    return (f"CertVerify\nДія: {action}\nЗапит: {request_id}\nЧас: {timestamp}\n"
            f"Мережа: {chain_id}\nКонтракт: {journal.lower()}")


def signer(action: str, request_id: int, timestamp: int, signature: str, chain_id: int, journal: str) -> str:
    if abs(time.time() - timestamp) > VALID_SECONDS:
        raise HTTPException(401, "Підпис прострочено. Підпишіть запит ще раз")
    try:
        text = encode_defunct(text=message(action, request_id, timestamp, chain_id, journal))
        return Account.recover_message(text, signature=signature)
    except Exception as error:
        raise HTTPException(401, "Підпис пошкоджено") from error
