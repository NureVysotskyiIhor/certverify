"""Ознаки зображення для базового методу і моделі на таблиці. Використовують лише сам файл.

Запуск: python ml/src/features.py --data ml/data
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

BLOCK = 16
ELA_QUALITY = 90

FEATURES = {
    "ela_mean": "середня різниця після повторного стиснення (ELA)",
    "ela_p99": "99-й перцентиль ELA по блоках",
    "ela_ratio_max": "найбільша ELA блоку відносно його контрасту",
    "ela_ratio_std": "розкид відносної ELA між блоками",
    "ela_low_share": "частка контрастних блоків із занадто малою ELA",
    "noise_mean": "середній шум фону",
    "noise_std": "розкид шуму між блоками фону",
    "noise_min": "найменший шум серед ділянок фону",
    "noise_cv": "відносний розкид шуму фону",
    "blur_min": "найменша різкість серед блоків із текстом",
    "blur_max": "найбільша різкість серед блоків із текстом",
    "blur_cv": "відносний розкид різкості тексту",
    "blockiness": "помітність сітки JPEG 8×8",
    "chroma_std": "розкид кольорового шуму між блоками фону",
    "edge_density": "частка пікселів на контурах",
    "brightness": "середня яскравість",
}


def ela_map(image: np.ndarray, quality: int = ELA_QUALITY) -> np.ndarray:
    """Error Level Analysis: наскільки зміниться кожен піксель, якщо стиснути файл ще раз."""
    _, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return cv2.absdiff(image, cv2.imdecode(data, cv2.IMREAD_COLOR)).max(axis=2).astype(np.float32)


def block_mean(values: np.ndarray, size: int = BLOCK) -> np.ndarray:
    height, width = (n // size * size for n in values.shape)
    return values[:height, :width].reshape(height // size, size, width // size, size).mean(axis=(1, 3))


def block_std(values: np.ndarray, size: int = BLOCK) -> np.ndarray:
    return np.sqrt(np.maximum(block_mean(values ** 2, size) - block_mean(values, size) ** 2, 0))


def extract(path: Path) -> dict:
    image = cv2.imread(str(path))
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    residual = gray - cv2.medianBlur(gray, 3)
    contrast = block_std(gray)
    text, paper = contrast > 25, contrast < 6

    ela = block_mean(ela_map(image))
    ratio = ela[text] / contrast[text]
    noise = block_std(residual)
    # Шум оцінюємо по ділянках 3×3 блоки, повністю вільних від тексту: так менше випадкових мінімумів
    clean = cv2.erode(paper.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    smooth = cv2.blur(noise, (3, 3))[clean] if clean.any() else noise[paper]
    laplacian = np.abs(cv2.Laplacian(gray, cv2.CV_32F))
    sharp = block_mean(laplacian)[text] / contrast[text]
    chroma = block_std(cv2.cvtColor(image, cv2.COLOR_BGR2YCrCb)[..., 1].astype(np.float32))[paper]
    columns = np.abs(np.diff(gray, axis=1)).mean(axis=0)
    grid = np.arange(len(columns)) % 8 == 7
    values = {
        "ela_mean": ela.mean(), "ela_p99": np.percentile(ela, 99), "ela_ratio_max": ratio.max(),
        "ela_ratio_std": ratio.std(), "ela_low_share": (ratio < np.median(ratio) * 0.6).mean(),
        "noise_mean": smooth.mean(), "noise_std": smooth.std(), "noise_min": smooth.min(),
        "noise_cv": smooth.std() / (smooth.mean() + 1e-6),
        "blur_min": np.percentile(sharp, 1), "blur_max": np.percentile(sharp, 99), "blur_cv": sharp.std() / sharp.mean(),
        "blockiness": columns[grid].mean() / columns[~grid].mean(), "chroma_std": chroma.std(),
        "edge_density": (laplacian > 40).mean(), "brightness": gray.mean(),
    }
    return {"file": path.name, **{name: float(value) for name, value in values.items()}}


def build(data: Path, workers: int = 2) -> pd.DataFrame:
    meta = pd.read_csv(data / "dataset.csv")
    with ProcessPoolExecutor(workers) as pool:
        rows = list(pool.map(extract, [data / "images" / name for name in meta["file"]], chunksize=20))
    table = meta.merge(pd.DataFrame(rows), on="file")
    table.to_csv(data / "features.csv", index=False)
    return table


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path("ml/data"))
    table = build(parser.parse_args().data)
    print(table.shape)
