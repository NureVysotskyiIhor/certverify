"""Поєднання двох моделей: логістична регресія зважує їхні оцінки документа і дає одну ймовірність."""
import hashlib
import json

import numpy as np


def logit(score) -> np.ndarray:
    score = np.clip(np.asarray(score, dtype=np.float64), 1e-4, 1 - 1e-4)
    return np.log(score / (1 - score))


def fit(label, first, second) -> list:
    """Ваги шукаємо на валідаційній вибірці: її моделі під час навчання не бачили."""
    from sklearn.linear_model import LogisticRegression
    model = LogisticRegression(C=1.0).fit(np.column_stack([logit(first), logit(second)]), label)
    return [float(model.intercept_[0]), *map(float, model.coef_[0])]


def probability(weights, first, second):
    value = weights[0] + weights[1] * logit(first) + weights[2] * logit(second)
    result = 1 / (1 + np.exp(-value))
    return float(result) if np.ndim(result) == 0 else result


def manifest_hash(manifest: dict) -> str:
    """Хеш усього, від чого залежить рішення: файлів, ваг, порога і рівня."""
    content = {key: manifest[key] for key in ("files", "weights", "threshold", "level")}
    return "0x" + hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
