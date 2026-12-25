"""Підготовка даних: розбиття, ознаки блоків, карти слідів стиснення. Результат зберігається у ml/data/cache.

Розбиття робиться за сертифікатом: оригінал і його підробка завжди в одній вибірці.
Тестовий набір створено окремо, з іншим початковим числом генератора, і до фінального оцінювання він не використовується.
"""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

import blocks
import certgen
import traces

DATA = Path(__file__).resolve().parents[1] / "data"
HOLDOUT = DATA / "holdout"
CACHE = DATA / "cache"
TRAIN_CERTIFICATES, CERTIFICATES, TEST_CERTIFICATES = 2550, 3000, 600
TEST_SEED = 2026
CELLS_PER_STEP = blocks.STEP // traces.CELL
CELLS_PER_BLOCK = blocks.SIZE // traces.CELL
LOCAL = (["contrast", "brightness"] + [f"ghost_{q}" for q in blocks.QUALITIES[:6]]
         + [f"rel_ghost_{q}" for q in blocks.QUALITIES]
         + ["rel_median_noise", "rel_blur_noise", "rel_sharpness", "rel_chroma_blue", "rel_chroma_red", "rel_flat"])
TRACE = ["trace_mean", "trace_negative", "trace_lowest", "rel_trace", "trace_confidence", "first_quality", "last_quality"]
FEATURES = LOCAL + TRACE


def ensure_images() -> None:
    """Створює набори, якщо їх ще немає."""
    if not (DATA / "dataset.csv").exists():
        certgen.generate(DATA, CERTIFICATES)
    if not (HOLDOUT / "dataset.csv").exists():
        certgen.generate(HOLDOUT, TEST_CERTIFICATES, seed=TEST_SEED)


def table() -> pd.DataFrame:
    """Перелік зображень зі стовпцем part: train, valid або test."""
    main = pd.read_csv(DATA / "dataset.csv").assign(folder="")
    test = pd.read_csv(HOLDOUT / "dataset.csv").assign(folder="holdout", part="test")
    main["part"] = np.where(main["certificate_id"] < TRAIN_CERTIFICATES, "train", "valid")
    return pd.concat([main, test], ignore_index=True)


def windows(cells: np.ndarray, shape: tuple, reduce) -> np.ndarray:
    """Зводить карту клітинок 8×8 до сітки блоків 32×32 з кроком 16."""
    view = np.lib.stride_tricks.sliding_window_view(cells, (CELLS_PER_BLOCK, CELLS_PER_BLOCK))
    view = view[::CELLS_PER_STEP, ::CELLS_PER_STEP][:shape[0], :shape[1]]
    values = reduce(view)
    return np.pad(values, [(0, n - m) for n, m in zip(shape, values.shape)], mode="edge")


def describe(path: Path) -> tuple:
    """Ознаки блоків і карта слідів одного файлу. Цю саму функцію викликає сервіс-оракул."""
    local = blocks.block_features(path)
    shape = local.shape[:2]
    trace, first, confidence = traces.first_compression(path)
    mean = windows(trace, shape, lambda w: w.mean((2, 3)))
    negative = windows(np.minimum(trace, 0), shape, lambda w: w.mean((2, 3)))
    lowest = windows(cv2.blur(trace, (2, 2)), shape, lambda w: w.min((2, 3)))
    relative = np.zeros(shape, np.float32)
    bins = np.digitize(local[..., 0], blocks.CONTRAST_BINS)
    for index in np.unique(bins):
        same = bins == index
        relative[same] = (mean[same] - np.median(mean[same])) / (mean[same].std() + 0.2)
    whole = [np.full(shape, value, np.float32) for value in (confidence, first, traces.saved_quality(path))]
    return np.concatenate([local, np.stack([mean, negative, lowest, relative, *whole], -1)], -1).astype(np.float32), trace


def _one(args) -> tuple:
    folder, name = args
    return arrays(DATA / folder / "images" / name, DATA / folder / "masks" / name.replace(".jpg", ".png"))


def arrays(image_path: Path, mask_path: Path) -> tuple:
    """Усе, що потрібно моделям: ознаки блоків, карта слідів, частка змінених пікселів у блоках і клітинках."""
    features, trace = describe(image_path)
    share = blocks.block_labels(mask_path, features.shape[:2])
    cells = np.zeros(trace.shape, np.float32)
    if mask_path.exists():
        mask = (cv2.imread(str(mask_path), cv2.IMREAD_GRAYSCALE) > 0).astype(np.float32)
        height, width = trace.shape
        cells = cv2.resize(mask[:height * traces.CELL, :width * traces.CELL], (width, height), interpolation=cv2.INTER_AREA)
    return features.astype(np.float16), trace.astype(np.float16), share.astype(np.float16), cells.astype(np.float16)


def prepare(workers: int = 2) -> pd.DataFrame:
    """Рахує ознаки для всіх зображень один раз. Повертає перелік зображень."""
    ensure_images()
    images = table()
    target = CACHE / "features.npy"
    if target.exists() and len(np.load(target, mmap_mode="r")) == len(images):
        return images
    CACHE.mkdir(exist_ok=True)
    stores = None
    with ProcessPoolExecutor(workers) as pool:
        for index, found in enumerate(pool.map(_one, zip(images["folder"], images["file"]), chunksize=8)):
            if stores is None:
                names = ("features", "trace", "share", "cells")
                stores = [np.lib.format.open_memmap(CACHE / f"{n}.npy", "w+", np.float16, (len(images), *a.shape))
                          for n, a in zip(names, found)]
            for store, array in zip(stores, found):
                store[index] = array
            if index % 500 == 0:
                print(f"ознаки: {index} із {len(images)}", flush=True)
    for store in stores:
        store.flush()
    return images


def load(name: str) -> np.ndarray:
    return np.load(CACHE / f"{name}.npy", mmap_mode="r")


if __name__ == "__main__":
    print(prepare().groupby(["part", "label"]).size().unstack())
