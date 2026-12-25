"""Модель 1: градієнтний бустинг на ознаках блоків 32×32."""
import json
import time

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier

import dataset
import scoring

CLEAN_PER_IMAGE = 120
SEED = 0
GRID = [dict(learning_rate=rate, max_leaf_nodes=leaves, min_samples_leaf=size)
        for rate in (0.05, 0.1) for leaves in (15, 31, 63) for size in (20, 200)]


def sample(rows: np.ndarray, columns=slice(None), seed: int = SEED) -> tuple:
    """Усі змінені блоки і випадкова частина незмінених: змінених менше 1 %."""
    features, share = dataset.load("features"), dataset.load("share")
    rng, x, y = np.random.default_rng(seed), [], []
    for row in rows:
        values, changed = np.asarray(features[row]).reshape(-1, features.shape[-1]), np.asarray(share[row]).ravel()
        clean = rng.choice(np.flatnonzero(changed == 0), CLEAN_PER_IMAGE, replace=False)
        index = np.concatenate([np.flatnonzero(changed > 0.5), clean])
        x.append(values[index][:, columns])
        y.append(changed[index] > 0.5)
    return np.concatenate(x).astype(np.float32), np.concatenate(y)


def fit(x, y, **options) -> HistGradientBoostingClassifier:
    model = HistGradientBoostingClassifier(max_iter=800, early_stopping=True, validation_fraction=0.1, n_iter_no_change=20,
                                           random_state=SEED, **options)
    return model.fit(x, y)


def predict(model, rows, columns=slice(None), batch: int = 40) -> np.ndarray:
    """Карти ймовірностей [зображення, рядки, стовпці]."""
    features = dataset.load("features")
    result = np.empty((len(rows), *features.shape[1:3]), np.float32)
    for start in range(0, len(rows), batch):
        part = np.asarray(features[rows[start:start + batch]], np.float32)[..., columns]
        flat = model.predict_proba(part.reshape(-1, part.shape[-1]))[:, 1]
        result[start:start + batch] = flat.reshape(part.shape[:3])
    return result


def scores(maps: np.ndarray) -> np.ndarray:
    return np.array([scoring.document_score(m) for m in maps])


def search(images) -> list:
    """Перебір гіперпараметрів. Якість міряється лише на валідаційній вибірці."""
    train, valid = (np.flatnonzero(images["part"] == part) for part in ("train", "valid"))
    label = images["label"].to_numpy()[valid]
    x, y = sample(train)
    print("блоків для навчання:", len(y), "змінених:", int(y.sum()), flush=True)
    results = []
    for options in GRID:
        start = time.perf_counter()
        model = fit(x, y, **options)
        seconds = time.perf_counter() - start
        score = scores(predict(model, valid))
        found = scoring.metrics(label, score, scoring.choose_threshold(label, score))
        results.append({**options, "trees": int(model.n_iter_), "seconds": seconds, **found})
        print(json.dumps({k: round(v, 4) for k, v in results[-1].items()}), flush=True)
    return results


if __name__ == "__main__":
    images = dataset.prepare()
    found = search(images)
    (dataset.DATA.parent / "results").mkdir(exist_ok=True)
    (dataset.DATA.parent / "results" / "boosting_search.json").write_text(json.dumps(found, indent=2), encoding="utf8")
