"""Спільне для всіх моделей: оцінка документа за картою правок, метрики, довірчі інтервали."""
import cv2
import numpy as np
from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score, roc_auc_score

MAX_FALSE_ALARMS = 0.05  # вимога N2: не більше 5 % хибних тривог


def smooth(probability: np.ndarray) -> np.ndarray:
    return cv2.blur(probability.astype(np.float32), (3, 3))


def document_score(probability: np.ndarray) -> float:
    """Найбільша згладжена ймовірність на аркуші: одна правлена ділянка робить підробленим увесь документ."""
    return float(smooth(probability).max())


def choose_threshold(label: np.ndarray, score: np.ndarray, limit: float = MAX_FALSE_ALARMS) -> float:
    """Поріг із найбільшим F1 серед тих, що дають не більше limit хибних тривог на валідаційній вибірці."""
    label, score = np.asarray(label), np.asarray(score)
    options = np.unique(score)
    allowed = [t for t in options if (score[label == 0] >= t).mean() <= limit]
    return float(max(allowed, key=lambda t: f1_score(label, score >= t)))


def metrics(label, score, threshold: float) -> dict:
    label, score = np.asarray(label), np.asarray(score)
    predicted = score >= threshold
    return {"f1": f1_score(label, predicted), "precision": precision_score(label, predicted, zero_division=0),
            "recall": recall_score(label, predicted), "roc_auc": roc_auc_score(label, score),
            "pr_auc": average_precision_score(label, score), "false_alarms": float(predicted[label == 0].mean())}


def bootstrap(certificate, label, score, threshold: float, repeats: int = 1000, seed: int = 0) -> dict:
    """95 % довірчі інтервали. Випадково вибираються сертифікати, а не файли: оригінал і підробка пов'язані."""
    rng = np.random.default_rng(seed)
    certificate, label, score = map(np.asarray, (certificate, label, score))
    groups = [np.flatnonzero(certificate == c) for c in np.unique(certificate)]
    samples = []
    for _ in range(repeats):
        index = np.concatenate([groups[i] for i in rng.integers(len(groups), size=len(groups))])
        samples.append(metrics(label[index], score[index], threshold))
    return {name: [float(np.percentile([s[name] for s in samples], q)) for q in (2.5, 97.5)] for name in samples[0]}


def iou(predicted: np.ndarray, truth: np.ndarray) -> float:
    union = np.logical_or(predicted, truth).sum()
    return float(np.logical_and(predicted, truth).sum() / union) if union else 1.0
