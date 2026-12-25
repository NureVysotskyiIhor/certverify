"""Експеримент 4: навантаження. 10, 50, 100, 200 користувачів, кожен рівень 5 разів по 15 секунд.

Користувач раз на секунду (0,5–1,5 с) робить одну дію: 40 % – стан запиту, 25 % – звіт, 20 % – скан, 10 % – картка моделі,
5 % – завантаження нового скана. Навантаження створює окремий процес на тому самому комп'ютері, тому результат трохи занижений.
Другий прохід – схожі дії в централізованому варіанті. Третій – черга оракула: кілька сканів одночасно.
"""
import argparse
import asyncio
import random
import time
from collections import Counter

import httpx

from common import FORGED, ORIGINAL, ROOT, Lab, Server, local_account, reset_database, save, sha256, summary, unique

LEVELS, REPEATS, SECONDS, WARMUP = (10, 50, 100, 200), 5, 15, 3
MIX = (("стан", 0.40), ("звіт", 0.25), ("скан", 0.20), ("картка", 0.10), ("завантаження", 0.05))


async def users(count: int, request) -> list:
    """Кожен користувач чекає на відповідь, думає і робить наступну дію. Повертає (дія, секунди, код)."""
    found, begin = [], time.perf_counter()
    limits = httpx.Limits(max_connections=count, max_keepalive_connections=count)
    async with httpx.AsyncClient(limits=limits, timeout=60) as client:
        async def user(index: int) -> None:
            await asyncio.sleep(random.random())
            while time.perf_counter() - begin < SECONDS + WARMUP:
                kind = random.choices([k for k, _ in MIX], [w for _, w in MIX])[0]
                start = time.perf_counter()
                try:
                    code = (await request(client, kind, index)).status_code
                except httpx.HTTPError:
                    code = 0
                if start - begin > WARMUP:
                    found.append((kind, time.perf_counter() - start, code))
                await asyncio.sleep(random.uniform(0.5, 1.5))
        await asyncio.gather(*(user(i) for i in range(count)))
    return found


def series(request) -> list:
    result = []
    for count in LEVELS:
        for repeat in range(REPEATS):
            found = asyncio.run(users(count, request))
            good = [s for _, s, code in found if code == 200]
            row = {"users": count, "repeat": repeat, "requests": len(found), "errors": len(found) - len(good), "codes": dict(Counter(str(code) for _, _, code in found)), "rate": len(good) / SECONDS,
                   "all": summary(good), "kinds": {k: summary([s for kind, s, code in found if kind == k and code == 200]) for k, _ in MIX
                                                 if any(kind == k and code == 200 for kind, _, code in found)}}
            result.append(row)
            print(f"{count:4} користувачів, повтор {repeat + 1}: {row['rate']:.1f} запитів/с, медіана {1000 * row['all']['median']:.0f} мс, "
                  f"p95 {1000 * row['all']['p95']:.0f} мс, помилок {row['errors']}", flush=True)
    return result


def blockchain(lab: Lab, server: Server) -> list:
    """10 готових рішень для читання і 200 запитів зі згодою для завантаження, кожен зі своїм роботодавцем."""
    token = lab.issue(unique(ORIGINAL, 0))
    ready, http = [], httpx.Client(base_url=server.url, timeout=60)
    for index in range(10):
        number, content = lab.request(token), unique(FORGED, index)
        http.post(f"/requests/{number}/scan", headers=lab.headers(lab.employer, "завантажити скан", number),
                  files={"file": ("s.jpg", content, "image/jpeg")}).raise_for_status()
        lab.submit(number, content)
        ready.append(number)
        time.sleep(6 if index == 9 else 0)
    for number in ready:
        lab.wait_state(number)
    own = []
    for index in range(max(LEVELS)):
        account = local_account(100 + index)
        lab.rpc("hardhat_setBalance", account.address, hex(10 ** 19))
        own.append((account, lab.request(token, account)))
    signed = {}

    def headers(account, action: str, number: int) -> dict:
        """Гаманець підписує запит заздалегідь: час підпису на стороні користувача сервера не навантажує."""
        key = action, number
        if key not in signed or time.time() - signed[key][0] > 200:
            signed[key] = time.time(), lab.headers(account, action, number)
        return signed[key][1]

    async def request(client, kind: str, index: int):
        number, (account, mine) = ready[index % len(ready)], own[index]
        if kind == "стан":
            return await client.get(f"{server.url}/requests/{number}/status")
        if kind in ("звіт", "скан"):
            return await client.get(f"{server.url}/requests/{number}/{'report' if kind == 'звіт' else 'scan'}", headers=headers(lab.employer, "переглянути", number))
        if kind == "картка":
            return await client.get(f"{server.url}/model")
        return await client.post(f"{server.url}/requests/{mine}/scan", headers=headers(account, "завантажити скан", mine), files={"file": ("s.jpg", FORGED, "image/jpeg")})
    return series(request)


def central(server: Server) -> list:
    http = httpx.Client(base_url=server.url, timeout=60)
    tokens = {role: http.post(f"/users/{role}").json() for role in ("institution", "holder", "employer")}
    as_ = lambda role: {"Authorization": f"Bearer {tokens[role]['token']}"}
    certificate = http.post("/certificates", params={"holder": tokens["holder"]["id"], "digest": "0x1"}, headers=as_("institution")).json()["id"]
    check = http.post("/checks", params={"certificate": certificate}, headers=as_("employer")).json()["id"]

    async def request(client, kind: str, index: int):
        if kind == "картка":
            return await client.get(f"{server.url}/model")
        if kind == "завантаження":  # запис у базу того самого розміру: новий запит на перевірку
            return await client.post(f"{server.url}/checks", params={"certificate": certificate}, headers=as_("employer"))
        return await client.get(f"{server.url}/checks/{check}", headers=as_("employer"))
    return series(request)


def queue(lab: Lab, server: Server, sizes, block: int = 0, repeats: int = REPEATS) -> list:
    """Скільки рішень за хвилину дає оракул, коли скани подано одночасно."""
    http, token, result = httpx.Client(base_url=server.url, timeout=60), lab.issue(unique(ORIGINAL, 1)), []
    for size in sizes:
        for repeat in range(repeats):
            account, numbers = local_account(400 + len(result)), []
            lab.rpc("hardhat_setBalance", account.address, hex(10 ** 19))
            for index in range(size):
                if index % 9 == 0:  # обмеження: 10 завантажень за хвилину з однієї адреси
                    account = local_account(1000 + 50 * len(result) + index)
                    lab.rpc("hardhat_setBalance", account.address, hex(10 ** 19))
                number, content = lab.request(token, account), unique(FORGED, index)
                http.post(f"/requests/{number}/scan", headers=lab.headers(account, "завантажити скан", number),
                          files={"file": ("s.jpg", content, "image/jpeg")}).raise_for_status()
                numbers.append((number, content, account))
            if block:
                lab.rpc("evm_setAutomine", False)
            for number, content, account in numbers:  # усі подання в одному блоці
                call = lab.journal.functions.submitScan(number, sha256(content))
                tx = call.build_transaction({"from": account.address, "gas": 120_000, "nonce": lab.web3.eth.get_transaction_count(account.address, "pending")})
                lab.web3.eth.send_raw_transaction(account.sign_transaction(tx).raw_transaction)
            start = time.perf_counter()
            if block:
                lab.rpc("evm_mine")
                lab.rpc("evm_setIntervalMining", block * 1000)
            for number, _, _ in numbers:
                lab.wait_state(number, timeout=600)
            seconds = time.perf_counter() - start
            if block:
                lab.rpc("evm_setIntervalMining", 0)
                lab.rpc("evm_setAutomine", True)
            result.append({"scans": size, "repeat": repeat, "seconds": seconds, "per_minute": 60 * size / seconds})
            print(result[-1], flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("part", choices=("api", "central", "queue", "queue-blocks"))
    part = parser.parse_args().part
    reset_database()
    if part == "central":
        with Server(8101, "service:app", ROOT / "experiments" / "centralized") as server:
            return save("load-central", central(server))
    lab = Lab()
    with Server() as server:
        if part == "api":
            save("load-api", blockchain(lab, server))
        elif part == "queue":
            save("queue-local", queue(lab, server, (5, 10, 20)))
        else:
            save("queue-12s", queue(lab, server, (10,), block=12))


if __name__ == "__main__":
    main()
