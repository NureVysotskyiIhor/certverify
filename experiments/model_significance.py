"""Експеримент 5: чи значуща різниця між моделями на тестовій вибірці.

Дві перевірки на тих самих документах: критерій Мак-Немара (хто частіше має рацію там, де моделі розходяться)
і бутстреп різниці F1 та ROC-AUC за сертифікатами. Для шести порівнянь поріг 0,05 ділиться на шість (поправка Бонферроні).
"""
import json
from itertools import combinations

import numpy as np
from scipy.stats import binomtest
from sklearn.metrics import f1_score, roc_auc_score

from common import ROOT, save

import dataset

NAMES, REPEATS = ("ela", "boosting", "cnn", "both"), 2000


def compare(label, certificate, first, second, seed: int = 0) -> dict:
    """first і second – пари (оцінки, поріг)."""
    (a, ta), (b, tb) = first, second
    right_a, right_b = (a >= ta) == label, (b >= tb) == label
    only_a, only_b = int((right_a & ~right_b).sum()), int((right_b & ~right_a).sum())
    rng, groups = np.random.default_rng(seed), [np.flatnonzero(certificate == c) for c in np.unique(certificate)]
    f1, auc = [], []
    for _ in range(REPEATS):
        i = np.concatenate([groups[g] for g in rng.integers(len(groups), size=len(groups))])
        f1.append(f1_score(label[i], b[i] >= tb) - f1_score(label[i], a[i] >= ta))
        auc.append(roc_auc_score(label[i], b[i]) - roc_auc_score(label[i], a[i]))
    interval = lambda values: [float(np.percentile(values, q)) for q in (2.5, 97.5)]
    return {"only_first_right": only_a, "only_second_right": only_b, "p": float(binomtest(only_b, only_a + only_b).pvalue) if only_a + only_b else 1.0,
            "f1_difference": f1_score(label, b >= tb) - f1_score(label, a >= ta), "f1_interval": interval(f1),
            "auc_difference": roc_auc_score(label, b) - roc_auc_score(label, a), "auc_interval": interval(auc)}


def main() -> None:
    folder = ROOT / "ml" / "results"
    results = json.loads((folder / "results.json").read_text(encoding="utf8"))
    scores, images = np.load(folder / "scores.npz"), dataset.table()
    test = images[images["part"] == "test"]
    label, certificate = test["label"].to_numpy(), test["certificate_id"].to_numpy()
    pair = lambda name: (scores[f"{name}_test"], results[name]["threshold"])
    found = [{"first": a, "second": b, **compare(label, certificate, pair(a), pair(b))} for a, b in combinations(NAMES, 2)]
    second = folder / "scores_v2.npz"
    versions = None
    if second.exists():
        threshold = json.loads((ROOT / "ml" / "models" / "v2" / "manifest.json").read_text(encoding="utf8"))["threshold"]
        versions = compare(label, certificate, pair("both"), (np.load(second)["test"], threshold))
    for row in found:
        print(row)
    print("версії", versions)
    save("significance", {"alpha": 0.05 / len(found), "models": found, "versions": versions})


if __name__ == "__main__":
    main()
