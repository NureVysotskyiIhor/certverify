"""Експерименти 3 і 8: час повного сценарію по кроках у системі з блокчейном і в централізованому варіанті.

python experiments/scenario.py [повторів]        – локальна мережа, блок одразу
python experiments/scenario.py 10 --blocks 12    – блок раз на 12 секунд, як у Sepolia
"""
import argparse
import random
import time

import httpx

from common import FORGED, ORIGINAL, ROOT, Lab, Server, State, database, local_account, reset_database, save, sha256, summary, unique

CENTRAL = ROOT / "experiments" / "centralized"


def blockchain(lab: Lab, url: str, number: int, pause) -> dict:
    """Один прохід сценарію. Кроки від скана до рішення: підпис, завантаження, транзакція, очікування оракула, модель, запис рішення."""
    spent, http, connection = {}, httpx.Client(base_url=url, timeout=60), database()

    def step(name, action):
        start = time.perf_counter()
        result = action()
        spent[name] = time.perf_counter() - start
        return result

    original, forged = unique(ORIGINAL, number), unique(FORGED, number)
    employer = local_account(6000 + number)  # щоразу інший роботодавець: з однієї адреси дозволено 10 завантажень за хвилину
    lab.rpc("hardhat_setBalance", employer.address, hex(10 ** 19))
    pause()
    token = step("видача", lambda: lab.issue(original))
    pause()
    request = step("запит", lambda: lab.request(token, employer, consent=False))
    pause()
    step("згода", lambda: lab.send(lab.holder, lab.journal.functions.giveConsent(request)))
    pause()
    headers = step("підпис", lambda: lab.headers(employer, "завантажити скан", request))
    step("завантаження", lambda: http.post(f"/requests/{request}/scan", headers=headers, files={"file": ("s.jpg", forged, "image/jpeg")}).raise_for_status())
    step("транзакція submitScan", lambda: lab.submit(request, forged, employer))

    def until(query):
        while not (row := connection.execute(query, (request,)).fetchone()):
            time.sleep(0.01)
        return row
    step("очікування оракула", lambda: until("SELECT 1 FROM oracle_jobs WHERE request_id = %s"))
    step("аналіз моделлю", lambda: until("SELECT 1 FROM oracle_jobs WHERE request_id = %s AND verdict_tx IS NOT NULL"))
    step("транзакція submitVerdict", lambda: lab.wait_state(request, step=0.02))
    assert lab.state(request) == State.SUSPICIOUS
    connection.close()
    return spent


def central(url: str, number: int) -> dict:
    spent, http = {}, httpx.Client(base_url=url, timeout=60)
    tokens = {role: http.post(f"/users/{role}").json() for role in ("institution", "holder", "employer")}
    as_ = lambda role: {"Authorization": f"Bearer {tokens[role]['token']}"}

    def step(name, action):
        start = time.perf_counter()
        response = action()
        response.raise_for_status()
        spent[name] = time.perf_counter() - start
        return response.json()

    original, forged = unique(ORIGINAL, number), unique(FORGED, number)
    certificate = step("видача", lambda: http.post("/certificates", params={"holder": tokens["holder"]["id"], "digest": sha256(original)}, headers=as_("institution")))["id"]
    check = step("запит", lambda: http.post("/checks", params={"certificate": certificate}, headers=as_("employer")))["id"]
    step("згода", lambda: http.post(f"/checks/{check}/consent", headers=as_("holder")))
    step("завантаження", lambda: http.post(f"/checks/{check}/scan", headers=as_("employer"), files={"file": ("s.jpg", forged, "image/jpeg")}))
    start = time.perf_counter()
    while (state := http.get(f"/checks/{check}", headers=as_("employer")).json()["state"]) == "analyzing":
        time.sleep(0.02)
    spent["аналіз моделлю"] = time.perf_counter() - start
    assert state == "suspicious"
    return spent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("repeats", type=int, nargs="?", default=30)
    parser.add_argument("--blocks", type=int, default=0)
    options = parser.parse_args()
    lab, runs = Lab(), []
    reset_database()
    pause = (lambda: time.sleep(random.random() * options.blocks)) if options.blocks else lambda: None
    with Server() as server:
        if options.blocks:
            lab.rpc("evm_setAutomine", False)
            lab.rpc("evm_setIntervalMining", options.blocks * 1000)
        try:
            for number in range(options.repeats):
                time.sleep(random.random() * 5)  # фаза опитування оракула випадкова
                runs.append(blockchain(lab, server.url, number, pause))
                print(number + 1, {k: round(v, 3) for k, v in runs[-1].items()}, flush=True)
        finally:
            lab.rpc("evm_setIntervalMining", 0)
            lab.rpc("evm_setAutomine", True)
    after = ("підпис", "завантаження", "транзакція submitScan", "очікування оракула", "аналіз моделлю", "транзакція submitVerdict")
    result = {"runs": runs, "steps": {name: summary([r[name] for r in runs]) for name in runs[0]},
              "scan_to_verdict": summary([sum(r[name] for name in after) for r in runs])}
    print("від скана до рішення", result["scan_to_verdict"])
    if options.blocks:
        return save(f"scenario-{options.blocks}s", result)
    save("scenario-local", result)
    reset_database()
    with Server(8101, "service:app", CENTRAL) as server:
        runs = [central(server.url, number) for number in range(options.repeats + 1)][1:]  # перший прохід – прогрів
    save("scenario-central", {"runs": runs, "steps": {name: summary([r[name] for r in runs]) for name in runs[0]},
                              "scan_to_verdict": summary([r["завантаження"] + r["аналіз моделлю"] for r in runs])})


if __name__ == "__main__":
    main()
