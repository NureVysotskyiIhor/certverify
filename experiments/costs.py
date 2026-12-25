"""Експеримент 12: вартість експлуатації за виміряним газом і цінами з contracts/reports/prices.json.

Операція – одна повна перевірка скана (запит, згода, подання, рішення). Видача сертифіката рахується окремо.
Для Arbitrum дані в Ethereum оцінено зверху: 16 газу за байт без стиснення і без дешевших blob-даних.
"""
import json

from common import ROOT, save

DAYS, LOADS = 30, (10, 100, 1000, 10_000)
CHECK = ("createRequest", "giveConsent", "submitScan (хеш інший)", "submitVerdict")


def main() -> None:
    report = json.loads((ROOT / "contracts" / "reports" / "cost.json").read_text(encoding="utf8"))
    prices = json.loads((ROOT / "contracts" / "reports" / "prices.json").read_text(encoding="utf8"))
    server = prices["server"]["eurMonth"] * prices["server"]["usdPerEur"]
    rows = {row["name"]: row for row in report["rows"]}
    def one(names) -> dict:
        total = lambda key: sum(rows[n][key] for n in names)
        return {"gas": total("gas"), "l1_normal": total("normal"), "l1_high": total("high"), "l2": total("l2Execution") + total("l2DataMax")}
    check, issue = one(CHECK), one(["issue"])
    months = [{"per_day": load, **{key: server + DAYS * load * check[key] for key in ("l1_normal", "l1_high", "l2")}, "central": server} for load in LOADS]
    for row in months:
        print(row)
    print("перевірка", check, "видача", issue)
    save("costs", {"check": check, "issue": issue, "server": server, "months": months})


if __name__ == "__main__":
    main()
