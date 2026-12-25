"""Локальні ознаки: зображення ділиться на блоки 32×32 з кроком 16, кожен порівнюється з подібними блоками
того самого документа. Правка займає малу частину аркуша, тому шукати її потрібно локально."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

SIZE, STEP = 32, 16
QUALITIES = (60, 70, 75, 80, 85, 90, 95)
CONTRAST_BINS = [3, 8, 20, 40, 60]


def window_mean(values: np.ndarray) -> np.ndarray:
    means = cv2.boxFilter(values.astype(np.float32), -1, (SIZE, SIZE), anchor=(0, 0), borderType=cv2.BORDER_REFLECT)
    return means[:values.shape[0] - SIZE:STEP, :values.shape[1] - SIZE:STEP]


def block_features(path: Path) -> np.ndarray:
    """Масив [рядки, стовпці, ознаки]."""
    image = cv2.imread(str(path))
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    ycc = cv2.cvtColor(image, cv2.COLOR_BGR2YCrCb).astype(np.float32)
    contrast = np.sqrt(np.maximum(window_mean(gray ** 2) - window_mean(gray) ** 2, 0))
    layers = []
    for quality in QUALITIES:  # «JPEG ghost»: похибка повторного стиснення з різною якістю
        _, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
        again = cv2.cvtColor(cv2.imdecode(data, cv2.IMREAD_COLOR), cv2.COLOR_BGR2GRAY).astype(np.float32)
        layers.append(window_mean((again - gray) ** 2))
    layers.append(window_mean((gray - cv2.medianBlur(gray, 3)) ** 2))
    layers.append(window_mean((gray - cv2.GaussianBlur(gray, (0, 0), 1.5)) ** 2))
    layers.append(window_mean(np.abs(cv2.Laplacian(gray, cv2.CV_32F))))
    layers += [window_mean(cv2.Laplacian(ycc[..., channel], cv2.CV_32F) ** 2) for channel in (1, 2)]
    layers.append(window_mean(np.abs(np.diff(gray, axis=1, append=gray[:, -1:])) < 0.5))
    values = np.log1p(np.stack(layers, -1))

    relative = np.zeros_like(values)
    bins = np.digitize(contrast, CONTRAST_BINS)
    for index in np.unique(bins):
        same = bins == index
        relative[same] = (values[same] - np.median(values[same], axis=0)) / (values[same].std(axis=0) + 0.05)
    ghost_shape = values[..., :6] - values[..., 6:7]
    base = np.stack([contrast, window_mean(gray)], -1)
    return np.concatenate([base, ghost_shape, relative], -1).astype(np.float32)


def block_labels(mask_path: Path, shape: tuple) -> np.ndarray:
    """Частка змінених пікселів у кожному блоці; для оригіналу – нулі."""
    if not mask_path.exists():
        return np.zeros(shape, np.float32)
    return window_mean(cv2.imread(str(mask_path), cv2.IMREAD_GRAYSCALE) > 0)


def load(args) -> tuple:
    data, name = args
    features = block_features(data / "images" / name)
    return features, block_labels(data / "masks" / name.replace(".jpg", ".png"), features.shape[:2])


def load_many(data: Path, names, workers: int = 2) -> list:
    with ProcessPoolExecutor(workers) as pool:
        return list(pool.map(load, [(data, name) for name in names], chunksize=10))


def training_blocks(items: list, clean_per_image: int = 180, seed: int = 0) -> tuple:
    """Усі змінені блоки і випадкова вибірка незмінених."""
    rng = np.random.default_rng(seed)
    x, y = [], []
    for features, share in items:
        changed = features[share > 0.5]
        clean = features[share == 0]
        clean = clean[rng.choice(len(clean), min(clean_per_image, len(clean)), replace=False)]
        x += [changed, clean]
        y += [np.ones(len(changed)), np.zeros(len(clean))]
    return np.concatenate(x), np.concatenate(y)


def probability_map(model, features: np.ndarray) -> np.ndarray:
    flat = model.predict_proba(features.reshape(-1, features.shape[-1]))[:, 1]
    return cv2.blur(flat.reshape(features.shape[:2]).astype(np.float32), (3, 3))
