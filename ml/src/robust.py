"""Стійка версія моделі: друга версія навчається ще й на спотворених копіях сканів.

Запуск: python ml/src/robust.py. Перша версія має бути навчена (train.py).
Результати: ml/models/v2, ml/results/robust.json. Порівняння версій: experiments/model.
"""
import json
import pickle
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

import boosting
import cnn
import combine
import dataset
import scoring
import train
from distort import distort, move, random_distortion

FOLDER = train.MODELS / "v2"
CACHE = dataset.CACHE / "augmented"
SEED = 7
CNN_OPTIONS = dict(epochs=6, rate=1e-3, width=16)


def _one(args) -> tuple:
    index, folder, name = args
    rng = np.random.default_rng([SEED, index])
    kind, level, quality = random_distortion(rng)
    source = dataset.DATA / folder
    mask_path = source / "masks" / name.replace(".jpg", ".png")
    with tempfile.TemporaryDirectory() as temporary:
        path, mask_copy = Path(temporary) / name, Path(temporary) / "mask.png"
        path.write_bytes(distort(cv2.imread(str(source / "images" / name)), kind, level, rng, quality))
        if mask_path.exists():
            mask = cv2.imread(str(mask_path), cv2.IMREAD_GRAYSCALE)
            cv2.imwrite(str(mask_copy), move(mask, int(level)) if kind == "shift" else mask)
        return (*dataset.arrays(path, mask_copy), cnn.pack(path)), kind


def prepare(images: pd.DataFrame) -> pd.DataFrame:
    """Одна спотворена копія кожного скана з навчальної та валідаційної вибірок."""
    copies = images[images["part"] != "test"].copy()
    target = CACHE / "kinds.json"
    if not target.exists():
        CACHE.mkdir(exist_ok=True)
        names, stores, kinds = ("features", "trace", "share", "cells", "pixels"), None, []
        with ProcessPoolExecutor(2) as pool:
            for index, (arrays, kind) in enumerate(pool.map(_one, zip(copies.index, copies["folder"], copies["file"]), chunksize=8)):
                if stores is None:
                    stores = [np.lib.format.open_memmap(CACHE / f"{n}.npy", "w+", a.dtype, (len(copies), *a.shape)) for n, a in zip(names, arrays)]
                for store, array in zip(stores, arrays):
                    store[index] = array
                kinds.append(kind)
                if index % 500 == 0:
                    print(f"копії: {index} із {len(copies)}", flush=True)
        for store in stores:
            store.flush()
        target.write_text(json.dumps(kinds))
    return copies.assign(kind=json.loads(target.read_text()))


class Joined:
    """Два масиви один за одним: звичайні скани, потім спотворені копії. Читає лише потрібні рядки."""

    def __init__(self, first, second):
        self.parts, self.split = (first, second), len(first)
        self.shape = (len(first) + len(second), *first.shape[1:])

    def __getitem__(self, key):
        row, rest = (key[0], key[1:]) if isinstance(key, tuple) else (key, ())
        if np.ndim(row) == 0:
            part = int(row >= self.split)
            return self.parts[part][(int(row) - self.split * part, *rest)]
        return np.stack([self[(int(r), *rest)] for r in row])


def joined_loader():
    original = dataset.load
    return lambda name: Joined(original(name), np.load(CACHE / f"{name}.npy", mmap_mode="r"))


def main() -> None:
    images = dataset.prepare()
    copies = prepare(images)
    dataset.load = joined_loader()
    both = pd.concat([images, copies], ignore_index=True)
    rows, valid = (np.flatnonzero(both["part"] == part) for part in ("train", "valid"))
    test = np.flatnonzero(both["part"] == "test")
    label = both["label"].to_numpy()
    FOLDER.mkdir(exist_ok=True)

    first = json.loads((train.RESULTS / "results.json").read_text(encoding="utf8"))
    start = time.perf_counter()
    model = boosting.fit(*boosting.sample(rows), **first["boosting"]["options"])
    seconds = time.perf_counter() - start
    with open(FOLDER / "boosting.pkl", "wb") as file:
        pickle.dump(model, file)
    print("бустинг навчено", round(seconds), "с", flush=True)
    log = []
    if (FOLDER / "cnn.keras").exists():
        log = json.loads((train.RESULTS / "robust.json").read_text())["log"]
        network = cnn.keras.models.load_model(FOLDER / "cnn.keras", compile=False)
    else:
        network = cnn.train(both, path=FOLDER / "cnn.keras", log=log, start_from=train.MODELS / "cnn.keras", **CNN_OPTIONS)
        (train.RESULTS / "robust.json").write_text(json.dumps({"log": log}))
    cnn.export(network, FOLDER / "cnn.onnx")

    scores = {part: (boosting.scores(boosting.predict(model, index)), None) for part, index in (("valid", valid), ("test", test))}
    maps = {part: cnn.predict(network, index) for part, index in (("valid", valid), ("test", test))}
    scores = {part: (pair[0], boosting.scores(maps[part])) for part, pair in scores.items()}
    weights = combine.fit(label[valid], *scores["valid"])
    final = {part: combine.probability(weights, *pair) for part, pair in scores.items()}
    threshold = scoring.choose_threshold(label[valid], final["valid"])
    cells = dataset.load("cells")
    level = train.best_level(maps["valid"], cells[valid], label[valid])
    result = {"threshold": threshold, "weights": weights, "level": level, "test": scoring.metrics(label[test], final["test"], threshold),
              "interval": scoring.bootstrap(both["certificate_id"].to_numpy()[test], label[test], final["test"], threshold),
              **train.localization(maps["test"], cells[test], label[test], final["test"], threshold, level)}
    print(result, flush=True)
    results = {**first, "both": {**first["both"], **result}}
    train.publish(results, FOLDER, "certverify-detector-v2", "ml/models/v2/MODEL_CARD.md",
                  "Навчальні та валідаційні дані доповнено спотвореними копіями: повторне стиснення, шум, масштабування, зсув.")
    kinds = copies["kind"].value_counts().to_dict()
    (train.RESULTS / "robust.json").write_text(json.dumps({"both": result, "log": log, "boosting_seconds": seconds, "copies": kinds}, indent=2), encoding="utf8")
    np.savez_compressed(train.RESULTS / "scores_v2.npz", valid=final["valid"], test=final["test"])


if __name__ == "__main__":
    main()
