"""Спотворення сканів: те, що роблять месенджери, телефони та зловмисники. Розмір аркуша не змінюється."""
import cv2
import numpy as np

QUALITY = 92  # якість збереження після спотворення, якщо інше не вказано


def distort(image: np.ndarray, kind: str, level: float, rng: np.random.Generator, quality: int = QUALITY) -> bytes:
    """Повертає файл JPEG. kind: save, recompress, noise, scale, shift, blur, contrast."""
    height, width = image.shape[:2]
    if kind == "recompress":
        quality = int(level)
    elif kind == "noise":  # гаусів шум зі стандартним відхиленням level
        image = np.clip(image + rng.normal(0, level, image.shape), 0, 255).astype(np.uint8)
    elif kind == "scale":  # зменшення і повернення до початкового розміру
        small = cv2.resize(image, None, fx=level, fy=level, interpolation=cv2.INTER_AREA)
        image = cv2.resize(small, (width, height), interpolation=cv2.INTER_CUBIC)
    elif kind == "blur":  # у навчанні другої версії не використано
        image = cv2.GaussianBlur(image, (0, 0), level)
    elif kind == "contrast":  # у навчанні другої версії не використано
        image = np.clip((image.astype(np.float32) - 128) * level + 128, 0, 255).astype(np.uint8)
    elif kind == "shift":  # зсув на кілька пікселів збиває сітку 8×8
        image = move(image, int(level))
    elif kind != "save":
        raise ValueError(kind)
    return cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes()


def move(image: np.ndarray, pixels: int) -> np.ndarray:
    matrix = np.float32([[1, 0, pixels], [0, 1, pixels]])
    return cv2.warpAffine(image, matrix, image.shape[1::-1], flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_REPLICATE)


def random_distortion(rng: np.random.Generator) -> tuple:
    """Випадкове спотворення для навчання стійкої версії: вид, рівень, якість збереження."""
    kind = str(rng.choice(["recompress", "recompress", "noise", "scale", "shift"]))
    level = {"recompress": lambda: rng.uniform(55, 95), "noise": lambda: rng.uniform(1, 8),
             "scale": lambda: rng.uniform(0.55, 0.95), "shift": lambda: rng.integers(1, 8)}[kind]()
    return kind, float(level), int(rng.integers(80, 98))
