"""Графіки для звіту за збереженими результатами. Запуск: python ml/src/figures.py"""
import json
from pathlib import Path

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import FuncFormatter, MaxNLocator, ScalarFormatter
from sklearn.inspection import permutation_importance
from sklearn.metrics import confusion_matrix, precision_recall_curve, roc_curve

import boosting
import dataset
import scoring

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "docs" / "figures"
GREY, BLUE, RED, GREEN = "#9aa5ae", "#2f6690", "#c8553d", "#4c956c"
MODELS = {"ela": ("ELA з порогом", GREY), "boosting": ("Градієнтний бустинг", BLUE), "cnn": ("Згорткова мережа", RED), "both": ("Обидві моделі разом", GREEN)}
KINDS = ("boosting", "cnn", "both")
TYPES = {"digit_copy_move": "копіювання цифри", "date_replace": "заміна року", "grade_replace": "заміна оцінки",
         "field_erase": "стирання поля", "name_replace": "заміна прізвища", "seal_splice": "чужа печатка",
         "signature_splice": "чужий підпис"}
plt.rcParams.update({"font.family": ["Liberation Serif", "DejaVu Sans"], "font.size": 13, "axes.spines.top": False, "axes.spines.right": False})


def comma(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def save(fig, name: str) -> None:
    for ax in fig.axes:
        for axis in (ax.xaxis, ax.yaxis):
            if isinstance(axis.get_major_formatter(), ScalarFormatter) and axis.get_scale() == "linear":
                axis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}".replace(".", ",")))
    fig.tight_layout()
    fig.savefig(OUT / f"{name}.png", dpi=170)
    plt.close(fig)


def training(log: list) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    epochs = [e["epoch"] for e in log]
    axes[0].plot(epochs, [e["loss"] for e in log], color=BLUE, label="навчання")
    axes[0].plot(epochs, [e["valid_loss"] for e in log], color=RED, label="валідація")
    axes[0].set(xlabel="Епоха", ylabel="Функція втрат")
    axes[0].legend(frameon=False)
    checked = [(e["epoch"], e["valid_roc_auc"]) for e in log if "valid_roc_auc" in e]
    axes[1].plot(*zip(*checked), "o-", color=GREEN)
    axes[1].set(xlabel="Епоха", ylabel="ROC-AUC документів, валідація")
    for ax in axes:
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    save(fig, "11_cnn_training")


def learning_curve(points: list) -> None:
    fig, ax = plt.subplots(figsize=(8, 4.2))
    x = [p["certificates"] for p in points]
    ax.plot(x, [p["train"] for p in points], "o-", color=GREY, label="документи з навчання")
    ax.plot(x, [p["valid"] for p in points], "o-", color=BLUE, label="валідація")
    ax.set_xscale("log")
    ax.set_xticks(x, [str(v) for v in x])
    ax.minorticks_off()
    ax.set(xlabel="Кількість сертифікатів у навчанні", ylabel="ROC-AUC")
    ax.legend(frameon=False)
    save(fig, "12_learning_curve")


def confusion(test, scores, results, final: str) -> None:
    fig, axes = plt.subplots(1, 4, figsize=(15, 4.2))
    for ax, (name, (title, _)) in zip(axes, MODELS.items()):
        matrix = confusion_matrix(test["label"], scores[f"{name}_test"] >= results[name]["threshold"])
        share = matrix / matrix.sum(axis=1, keepdims=True)
        ax.imshow(share, cmap="Blues", vmin=0, vmax=1)
        for (i, j), count in np.ndenumerate(matrix):
            ax.text(j, i, f"{count}\n{comma(100 * share[i, j], 1)} %", ha="center", va="center", color="white" if share[i, j] > 0.5 else "black")
        ax.set_xticks([0, 1], ["справжній", "підробка"])
        ax.set_yticks([0, 1], ["справжній", "підробка"], rotation=90, va="center")
        ax.set(title=title, xlabel="Відповідь моделі", ylabel="Насправді" if name == "ela" else "")
        ax.spines[:].set_visible(False)
    save(fig, "13_confusion")


def curves(test, scores, results) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.8))
    for name, (title, color) in MODELS.items():
        score, metrics = scores[f"{name}_test"], results[name]["test"]
        fpr, tpr, _ = roc_curve(test["label"], score)
        precision, recall, _ = precision_recall_curve(test["label"], score)
        axes[0].plot(fpr, tpr, color=color, label=f"{title}: {comma(metrics['roc_auc'])}")
        axes[1].plot(recall, precision, color=color, label=f"{title}: {comma(metrics['pr_auc'])}")
        axes[0].plot(metrics["false_alarms"], metrics["recall"], "o", color=color)
        axes[1].plot(metrics["recall"], metrics["precision"], "o", color=color)
    axes[0].plot([0, 1], [0, 1], ":", color="black", linewidth=1)
    axes[1].axhline(test["label"].mean(), linestyle=":", color="black", linewidth=1)
    axes[0].set(xlabel="Частка хибних тривог", ylabel="Частка знайдених підробок (recall)")
    axes[1].set(xlabel="Частка знайдених підробок (recall)", ylabel="Точність тривог (precision)", ylim=(0.25, 1.02))
    axes[0].legend(frameon=False, title="Площа під ROC-кривою", loc="lower right")
    axes[1].legend(frameon=False, title="Площа під PR-кривою", loc="center left", bbox_to_anchor=(0.08, 0.42))
    save(fig, "14_roc_pr")


def importance(images, model) -> pd.Series:
    """Наскільки падає якість блоків, якщо перемішати одну ознаку."""
    rows = np.flatnonzero(images["part"] == "valid")
    x, y = boosting.sample(rows, seed=1)
    pick = np.random.default_rng(0).choice(len(y), 20_000, replace=False)
    found = permutation_importance(model, x[pick], y[pick], scoring="roc_auc", n_repeats=5, random_state=0)
    values = pd.Series(found.importances_mean, dataset.FEATURES).sort_values().tail(14)
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    ax.barh(values.index, values, color=[RED if name in dataset.TRACE else BLUE for name in values.index])
    ax.set_xlabel("Падіння ROC-AUC блоків після перемішування ознаки")
    ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=c) for c in (RED, BLUE)], labels=["слід першого стиснення", "шум, різкість, стиснення"],
              frameon=False, loc="lower right")
    save(fig, "15_importance")
    return values


def comparison(results) -> None:
    names = {"f1": "F1", "roc_auc": "ROC-AUC", "pr_auc": "PR-AUC", "precision": "Precision", "recall": "Recall"}
    fig, ax = plt.subplots(figsize=(10, 4.6))
    for index, (name, (title, color)) in enumerate(MODELS.items()):
        values = np.array([results[name]["test"][m] for m in names])
        low, high = np.array([results[name]["interval"][m] for m in names]).T
        x = np.arange(len(names)) + (index - 1.5) * 0.21
        ax.bar(x, values, 0.2, color=color, label=title, yerr=[values - low, high - values], capsize=3, ecolor="#333333")
        for a, value, top in zip(x, values, high):
            ax.text(a, top + 0.015, comma(value), ha="center", fontsize=9)
    ax.set_xticks(range(len(names)), names.values())
    ax.set(ylabel="Значення на тестовій вибірці", ylim=(0, 1.12))
    ax.legend(frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.5, 1.13))
    save(fig, "16_comparison")


def hyperparameter(search: list) -> None:
    table = pd.DataFrame(search)
    fig, ax = plt.subplots(figsize=(8, 4.4))
    styles = {(0.05, 20): (GREY, "--"), (0.05, 200): (GREY, "-"), (0.1, 20): (BLUE, "--"), (0.1, 200): (BLUE, "-")}
    for (rate, size), part in table.groupby(["learning_rate", "min_samples_leaf"]):
        color, line = styles[rate, size]
        ax.plot(part["max_leaf_nodes"], part["roc_auc"], "o" + line, color=color, label=f"швидкість {comma(rate)}, лист від {size} блоків")
    ax.set_xticks([15, 31, 63])
    ax.set(xlabel="Найбільша кількість листків у дереві", ylabel="ROC-AUC, валідація")
    ax.legend(frameon=False, fontsize=11, ncol=2, loc="lower center", bbox_to_anchor=(0.5, 1.0))
    save(fig, "17_hyperparameter")


def errors_by_type(test, scores, results) -> pd.DataFrame:
    rows = {}
    for kind, title in TYPES.items():
        part = (test["type"] == kind).to_numpy()
        rows[title] = {name: float((scores[f"{name}_test"][part] >= results[name]["threshold"]).mean()) for name in KINDS} | {"count": int(part.sum())}
    table = pd.DataFrame(rows).T.sort_values("both")
    fig, ax = plt.subplots(figsize=(9, 5))
    y = np.arange(len(table))
    for shift, name in ((-0.27, "boosting"), (0, "cnn"), (0.27, "both")):
        bars = ax.barh(y + shift, table[name], 0.26, color=MODELS[name][1], label=MODELS[name][0])
        ax.bar_label(bars, [comma(v) for v in table[name]], padding=3, fontsize=11)
    ax.set_yticks(y, [f"{title} ({int(count)})" for title, count in table["count"].items()])
    ax.set(xlabel="Частка знайдених підробок", xlim=(0, 1.08))
    ax.legend(frameon=False, ncol=3, loc="lower center", bbox_to_anchor=(0.45, 1.0))
    save(fig, "18_errors_by_type")
    return table


def errors_by_quality(test, scores, results) -> pd.DataFrame:
    """Де модель помиляється: чи було друге стиснення слабшим за перше."""
    gap = (test["saved_quality"] - test["scan_quality"]).to_numpy()
    edges, labels = [-30, -10, 0, 10, 30], ["сильніше\nна 11–25", "сильніше\nна 1–10", "слабше\nна 0–9", "слабше\nна 10–25"]
    group = np.digitize(gap, edges[1:-1])
    forged = test["label"].to_numpy() == 1
    table = pd.DataFrame({name: [(scores[f"{name}_test"][forged & (group == g)] >= results[name]["threshold"]).mean() for g in range(4)]
                          for name in KINDS}, index=labels)
    table["count"] = [int((forged & (group == g)).sum()) for g in range(4)]
    fig, ax = plt.subplots(figsize=(8.5, 4.6))
    x = np.arange(4)
    for shift, name in ((-0.27, "boosting"), (0, "cnn"), (0.27, "both")):
        bars = ax.bar(x + shift, table[name], 0.26, color=MODELS[name][1], label=MODELS[name][0])
        ax.bar_label(bars, [comma(v) for v in table[name]], padding=2, fontsize=11)
    ax.set_xticks(x, [f"{l}\n({c} док.)" for l, c in zip(labels, table["count"])])
    ax.set(xlabel="Друге стиснення порівняно з першим, одиниці якості JPEG", ylabel="Частка знайдених підробок", ylim=(0, 1.12))
    ax.legend(frameon=False, loc="upper left")
    save(fig, "19_errors_by_quality")
    return table


def examples(images, scores, results, final: str) -> None:
    """Знайдена правка, пропущена правка і хибна тривога."""
    test = images[images["part"] == "test"].reset_index(drop=True)
    score, threshold = scores[f"{final}_test"], results[final]["threshold"]
    maps = np.load(dataset.CACHE / "maps.npz")["cnn_test"]
    forged = test["label"].to_numpy() == 1
    found = np.flatnonzero(forged & (score >= threshold) & (test["type"] == "name_replace"))
    missed = np.flatnonzero(forged & (score < threshold))
    alarm = np.flatnonzero(~forged & (score >= threshold))
    picks = [(found[0], "Знайдено: змінено прізвище")] + [(missed[0], f"Пропущено: {TYPES[test['type'][missed[0]]]}")] + ([(alarm[0], "Хибна тривога на справжньому документі")] if len(alarm) else [])
    fig, axes = plt.subplots(1, len(picks), figsize=(5.2 * len(picks), 4.2))
    for ax, (index, title) in zip(axes, picks):
        item = test.iloc[index]
        picture = cv2.cvtColor(cv2.imread(str(dataset.DATA / item["folder"] / "images" / item["file"])), cv2.COLOR_BGR2RGB)
        heat = cv2.resize(scoring.smooth(maps[index].astype(np.float32)), (picture.shape[1], picture.shape[0]))
        ax.imshow(picture)
        ax.imshow(np.ma.masked_less(heat, 0.1), cmap="autumn_r", alpha=0.6, vmin=0, vmax=1)
        mask = dataset.DATA / item["folder"] / "masks" / item["file"].replace(".jpg", ".png")
        if mask.exists():
            ax.contour(cv2.imread(str(mask), 0) > 0, levels=[0.5], colors=BLUE, linewidths=1.5)
        ax.set_title(f"{title}, {comma(100 * score[index], 0)} %", fontsize=12)
        ax.axis("off")
    save(fig, "20_examples")


if __name__ == "__main__":
    results = json.loads((ROOT / "results" / "results.json").read_text(encoding="utf8"))
    search = json.loads((ROOT / "results" / "boosting_search.json").read_text())
    scores = np.load(ROOT / "results" / "scores.npz")
    images = dataset.table()
    test = images[images["part"] == "test"].reset_index(drop=True)
    final = "both"
    training(json.loads((ROOT / "results" / "cnn_log.json").read_text()))
    learning_curve(results["curve"])
    confusion(test, scores, results, final)
    curves(test, scores, results)
    comparison(results)
    hyperparameter(search)
    print(errors_by_type(test, scores, results).round(3))
    print(errors_by_quality(test, scores, results).round(3))
    examples(images, scores, results, final)
    import pickle
    print(importance(images, pickle.loads((ROOT / "models" / "boosting.pkl").read_bytes())).round(4))
