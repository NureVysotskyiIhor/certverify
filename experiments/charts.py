"""Графіки експериментів за файлами з experiments/results. Запуск: python experiments/charts.py"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from common import RESULTS, read

import figures as style  # ml/src/figures.py: кольори, десяткова кома

BLUE, RED, GREEN, GREY, comma = style.BLUE, style.RED, style.GREEN, style.GREY, style.comma
ACTIONS = {"issue": "видача", "createRequest": "запит", "giveConsent": "згода", "submitScan": "подання\nскана", "submitVerdict": "рішення"}
FLOWS = {"підпис": "підпис", "завантаження": "завантаження скана", "транзакція submitScan": "транзакція роботодавця",
         "очікування оракула": "очікування оракула", "аналіз моделлю": "аналіз моделлю", "транзакція submitVerdict": "транзакція оракула"}


def box(ax, groups, color=BLUE, **options) -> None:
    drawn = ax.boxplot(groups, patch_artist=True, widths=0.55, medianprops={"color": "black"}, flierprops={"markersize": 4}, **options)
    for patch in drawn["boxes"]:
        patch.set(facecolor=color, alpha=0.75)


def latency() -> None:
    sources = [("latency-localhost", "Локальна мережа, блок одразу", 1000, "мс", BLUE), ("latency-localhost-12s", "Локальна мережа, блок раз на 12 с", 1, "с", GREEN)]
    if (RESULTS / "latency-sepolia.json").exists():
        sources.append(("latency-sepolia", "Sepolia", 1, "с", RED))
    fig, axes = plt.subplots(1, len(sources), figsize=(5.6 * len(sources), 4.4))
    for ax, (name, title, scale, unit, color) in zip(axes, sources):
        data = read(name)["samples"]
        box(ax, [[scale * s["seconds"] for s in data if s["action"] == a] for a in ACTIONS], color)
        ax.set_xticks(range(1, len(ACTIONS) + 1), ACTIONS.values(), fontsize=11)
        ax.set(title=title, ylabel=f"Час до появи в блоці, {unit}", ylim=(0, None))
    style.save(fig, "21_latency")


def gas() -> None:
    data = read("gas-growth")
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.4))
    x = [r["records"] for r in data["records"]]
    axes[0].plot(x, [np.mean(r["issue"]) / 1000 for r in data["records"]], "o-", color=BLUE, label="issue, наш контракт")
    axes[0].plot(x, [np.mean(r["createRequest"]) / 1000 for r in data["records"]], "o-", color=GREEN, label="createRequest, наш контракт")
    naive = [r for r in data["records"] if r["naive"]]
    axes[0].plot([r["records"] for r in naive], [np.mean(r["naive"]) / 1000 for r in naive], "o--", color=RED, label="перебір масиву, для порівняння")
    axes[0].set(xscale="log", yscale="log", xlabel="Кількість записів у контракті", ylabel="Газ, тис.")
    axes[0].legend(frameon=False, fontsize=11)
    axes[1].plot([t["bytes"] for t in data["text"]], [np.median(t["gas"]) / 1000 for t in data["text"]], "o-", color=BLUE)
    axes[1].set(xlabel="Довжина тексту в registerModel, байтів", ylabel="Газ, тис.", ylim=(0, None))
    for axis in (axes[0].xaxis, axes[0].yaxis):
        axis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    style.save(fig, "22_gas_growth")


def scenario() -> None:
    rows = [("scenario-local", "блок одразу"), ("scenario-12s", "блок раз на 12 с")]
    colors = [GREY, "#7fa7c4", BLUE, "#e0a458", RED, GREEN]
    fig, axes = plt.subplots(2, 1, figsize=(10.5, 4.6))
    for ax, (name, title) in zip(axes, rows):
        steps, left = read(name)["steps"], 0
        for (key, label), color in zip(FLOWS.items(), colors):
            value = steps[key]["mean"]
            ax.barh(0, value, left=left, color=color, label=label)
            if value > 0.04 * sum(steps[k]["mean"] for k in FLOWS):
                ax.text(left + value / 2, 0, comma(value, 1), ha="center", va="center", color="white", fontsize=12)
            left += value
        ax.set_yticks([0], [title], rotation=90, va="center")
        ax.set_ylim(-0.5, 0.5)
    axes[1].set_xlabel("Середній час кроку, с")
    axes[0].legend(frameon=False, ncol=3, loc="lower center", bbox_to_anchor=(0.5, 1.0))
    style.save(fig, "23_scenario")


def by_level(rows: list, value) -> tuple:
    levels = sorted({r["users"] for r in rows})
    groups = [[value(r) for r in rows if r["users"] == level] for level in levels]
    return levels, np.array([np.median(g) for g in groups]), np.array([min(g) for g in groups]), np.array([max(g) for g in groups])


def load() -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.4))
    for name, title, color in (("load-api", "система з блокчейном", BLUE), ("load-central", "централізований варіант", GREY)):
        rows = read(name)
        for ax, value in ((axes[0], lambda r: 1000 * r["all"]["p95"]), (axes[1], lambda r: r["rate"])):
            x, middle, low, high = by_level(rows, value)
            ax.errorbar(x, middle, [middle - low, high - middle], fmt="o-", color=color, capsize=3, label=title)
    axes[0].axhline(500, linestyle=":", color=RED)
    axes[0].text(12, 540, "ціль N7: 500 мс", color=RED, fontsize=11)
    axes[0].set(yscale="log", ylabel="95-й перцентиль відповіді, мс", xlabel="Одночасних користувачів")
    axes[0].yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    axes[1].set(ylabel="Успішних запитів за секунду", xlabel="Одночасних користувачів", ylim=(0, None))
    axes[1].legend(frameon=False)
    style.save(fig, "24_load")


def capacity() -> dict:
    """Скільки перевірок за хвилину витримує кожна частина окремо."""
    api, model = read("load-api"), read("scenario-local")["steps"]["аналіз моделлю"]["median"]
    values = {"API, запитів": 60 * max(np.median([r["rate"] for r in api if r["users"] == u]) for u in {r["users"] for r in api}),
              "Ethereum, 60 млн газу в блоці": 5 * 60_000_000 / 249_511, "модель на двох ядрах": 60 / model,
              "оракул, блок одразу": np.median([r["per_minute"] for r in read("queue-local") if r["scans"] == 20]),
              "оракул, блок раз на 12 с": np.median([r["per_minute"] for r in read("queue-12s")])}
    names = sorted(values, key=values.get)
    fig, ax = plt.subplots(figsize=(9.5, 3.8))
    bars = ax.barh(names, [values[n] for n in names], color=[RED] + [BLUE] * (len(names) - 1))
    ax.bar_label(bars, [comma(values[n], 1 if values[n] < 10 else 0) for n in names], padding=4)
    ax.set(xscale="log", xlabel="Операцій за хвилину", xlim=(1, 3 * max(values.values())))
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    style.save(fig, "25_bottleneck")
    return values


def significance() -> None:
    names = {"ela": "ELA", "boosting": "бустинг", "cnn": "мережа", "both": "обидві"}
    rows = read("significance")["models"]
    fig, ax = plt.subplots(figsize=(9, 4))
    for y, row in enumerate(reversed(rows)):
        low, high = row["f1_interval"]
        ax.plot([low, high], [y, y], color=BLUE if low > 0 else GREY, linewidth=3)
        ax.plot(row["f1_difference"], y, "o", color="black")
        ax.text(0.86, y, "p " + ("< 0,001" if row["p"] < 0.001 else f"= {comma(row['p'], 3)}"), va="center", fontsize=12)
    ax.axvline(0, linestyle=":", color="black")
    ax.set_yticks(range(len(rows)), [f"{names[r['second']]} – {names[r['first']]}" for r in reversed(rows)])
    ax.set(xlabel="Різниця F1 і 95 % довірчий інтервал", xlim=(-0.06, 1.02))
    style.save(fig, "26_significance")


def robustness() -> None:
    versions = read("robustness")["versions"]
    panels = (("recompress", "Повторне стиснення, якість JPEG", True), ("noise", "Шум, стандартне відхилення", False), ("scale", "Зменшення і повернення розміру", True))
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.2), sharey=True)
    for ax, (kind, title, reverse) in zip(axes, panels):
        for name, color, label in (("v1", BLUE, "версія 1"), ("v2", GREEN, "версія 2")):
            clean = versions[name]["conditions"][0]
            rows = [clean] + [r for r in versions[name]["conditions"] if r["kind"] == kind]
            value = np.array([r["f1"] for r in rows])
            low, high = np.array([r["interval"]["f1"] for r in rows]).T
            ax.errorbar(range(len(rows)), value, [value - low, high - value], fmt="o-", color=color, capsize=3, label=label)
        ax.set_xticks(range(len(rows)), ["без змін"] + [f"{r['level']:g}".replace(".", ",") for r in rows[1:]])
        ax.set(xlabel=title, ylim=(0, 1))
    axes[0].set_ylabel("F1")
    axes[0].legend(frameon=False)
    style.save(fig, "27_robustness")


def false_alarms() -> None:
    names = {"none": "без змін", "save": "збереження", "recompress": "стиснення", "noise": "шум", "scale": "розмір", "shift": "зсув", "blur": "розмиття", "contrast": "контраст"}
    versions = read("robustness")["versions"]
    fig, ax = plt.subplots(figsize=(12.5, 4.4))
    for shift, (name, color, label) in ((-0.2, ("v1", BLUE, "версія 1")), (0.2, ("v2", GREEN, "версія 2"))):
        rows = versions[name]["conditions"]
        ax.bar(np.arange(len(rows)) + shift, [100 * r["false_alarms"] for r in rows], 0.38, color=color, label=label)
    ax.axhline(5, linestyle=":", color=RED)
    ax.set_xticks(range(len(rows)), [names[r["kind"]] + (f"\n{r['level']:g}".replace(".", ",") if r["level"] else "") for r in rows], fontsize=10)
    ax.set(ylabel="Хибні тривоги, %", ylim=(0, None))
    ax.legend(frameon=False)
    style.save(fig, "28_false_alarms")


def attack() -> None:
    versions = read("robustness")["versions"]
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    for shift, key, color, label in ((-0.2, "recall_before", BLUE, "без атаки"), (0.2, "recall_after", RED, "найвигідніше спотворення")):
        bars = ax.bar(np.arange(2) + shift, [versions[v]["attack"][key] for v in ("v1", "v2")], 0.38, color=color, label=label)
        ax.bar_label(bars, [comma(versions[v]["attack"][key]) for v in ("v1", "v2")], padding=3)
    ax.set_xticks([0, 1], ["версія 1", "версія 2, навчена на спотворених копіях"])
    ax.set(ylabel="Частка знайдених підробок", ylim=(0, 1.1))
    ax.legend(frameon=False, ncol=2, loc="upper center")
    style.save(fig, "29_attack")


def data_size() -> None:
    rows = read("data-size")
    sizes = sorted({r["certificates"] for r in rows})
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for ax, key, title in ((axes[0], "roc_auc", "ROC-AUC, тест"), (axes[1], "f1", "F1, тест")):
        box(ax, [[r[key] for r in rows if r["certificates"] == s] for s in sizes])
        ax.set_xticks(range(1, len(sizes) + 1), sizes)
        ax.set(xlabel="Сертифікатів у навчанні", ylabel=title)
    style.save(fig, "30_data_size")


def central() -> None:
    fig, ax = plt.subplots(figsize=(9, 4.4))
    kinds = (("scenario-central", "централізований варіант", GREY), ("scenario-local", "блокчейн, блок одразу", "#7fa7c4"), ("scenario-12s", "блокчейн, блок раз на 12 с", BLUE))
    steps = ("видача", "запит", "згода", None)
    for index, (name, title, color) in enumerate(kinds):
        data = read(name)
        rows = [data["steps"][s] if s else data["scan_to_verdict"] for s in steps]
        middle, low, high = (np.array([1000 * r[k] for r in rows]) for k in ("median", "q1", "q3"))
        ax.bar(np.arange(4) + 0.27 * (index - 1), middle, 0.26, yerr=[middle - low, high - middle], capsize=3, color=color, label=title)
    ax.set_xticks(range(4), ["видача", "запит", "згода", "від скана\nдо рішення"])
    ax.set(yscale="log", ylabel="Медіана часу, мс")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    ax.legend(frameon=False, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2)
    style.save(fig, "31_central_latency")


def costs() -> None:
    rows = read("costs")["months"]
    x = [r["per_day"] for r in rows]
    fig, ax = plt.subplots(figsize=(8.5, 4.4))
    for key, title, color, line in (("l1_high", "Ethereum, дорогий день", RED, "--"), ("l1_normal", "Ethereum, звичайний день", RED, "-"),
                                    ("l2", "Arbitrum One, верхня межа", GREEN, "-"), ("central", "без блокчейну", GREY, "-")):
        ax.plot(x, [r[key] for r in rows], "o" + line, color=color, label=title)
    ax.set(xscale="log", yscale="log", xlabel="Перевірок за день", ylabel="Вартість за місяць, $")
    for axis in (ax.xaxis, ax.yaxis):
        axis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}".replace(",", " ")))
    ax.legend(frameon=False, fontsize=11)
    style.save(fig, "32_costs")


def failures() -> None:
    rows = read("failures")
    fig, ax = plt.subplots(figsize=(9, 3.8))
    middle = np.array([r["recovery"]["median"] for r in rows])
    ax.barh(range(len(rows)), middle, xerr=[middle - [r["recovery"]["min"] for r in rows], [r["recovery"]["max"] for r in rows] - middle], capsize=4, color=BLUE)
    names = ["вузол недоступний 20 с", "база недоступна 20 с", "сервер зупинено", "немає грошей на газ", "транзакцію відхилено"]
    ax.set_yticks(range(len(rows)), names)
    ax.invert_yaxis()
    ax.set_xlabel("Від відновлення до рішення в ланцюгу, с (медіана, межі)")
    style.save(fig, "33_failures")


if __name__ == "__main__":
    for draw in (latency, gas, scenario, load, capacity, significance, robustness, false_alarms, attack, data_size, central, costs, failures):
        try:
            print(draw.__name__, draw() or "")
        except FileNotFoundError as error:
            print(draw.__name__, "немає даних:", error.filename)
