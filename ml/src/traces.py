"""Сліди першого стиснення JPEG.

Скан стискали двічі: сканером і після пересилання. JPEG ділить зображення на клітинки 8×8 і округлює їхні
коефіцієнти до кратних кроку квантування. Після двох стиснень на гістограмах коефіцієнтів лишається слід
першого кроку. На вставленій ділянці цього сліду немає: вона стиснута лише один раз або зі зсувом сітки.

1. Другий крок квантування записано у самому файлі.
2. Якби стиснення було одне, гістограма була б такою, як у того самого зображення зі зсувом сітки на 4 пікселі.
3. Для кожної можливої якості першого стиснення моделюємо гістограму після двох стиснень і беремо найімовірнішу.
4. Для кожної клітинки рахуємо логарифм відношення правдоподібностей «два стиснення» проти «одне стиснення».
   Додатні значення – слід є, від'ємні – сліду немає, тобто клітинку могли змінити.
"""
from pathlib import Path

import numpy as np
from PIL import Image

CELL = 8
QUALITIES = np.arange(68, 98)
MAX_BIN = 40  # більші коефіцієнти трапляються рідко
ROUNDING = 0.5  # похибка від округлення пікселів між стисненнями
OUTLIERS = 0.05  # частка коефіцієнтів, які не підпорядковуються моделі
LUMINANCE = np.array([
    16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92, 49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100,
    103, 99]).reshape(8, 8)  # стандартна таблиця JPEG для яскравості
_k, _i = np.mgrid[:8, :8]
DCT = (np.sqrt(np.where(_k == 0, 1, 2) / 8) * np.cos((2 * _i + 1) * _k * np.pi / 16)).astype(np.float32)


def quantization(quality: int) -> np.ndarray:
    scale = 5000 // quality if quality < 50 else 200 - 2 * quality
    return np.clip((LUMINANCE * scale + 50) // 100, 1, 255)


FIRST_STEPS = np.array([quantization(int(q)) for q in QUALITIES])


def cells_dct(luma: np.ndarray) -> np.ndarray:
    """Коефіцієнти DCT усіх клітинок: [рядки, стовпці, 8, 8]."""
    height, width = (size // CELL * CELL for size in luma.shape)
    cells = luma[:height, :width].astype(np.float32) - 128
    cells = cells.reshape(height // CELL, CELL, width // CELL, CELL).transpose(0, 2, 1, 3)
    return DCT @ cells @ DCT.T


def histogram(bins: np.ndarray) -> np.ndarray:
    counts = np.bincount(np.minimum(np.abs(bins), MAX_BIN).astype(np.int32), minlength=MAX_BIN + 1) + 0.5
    return counts / counts.sum()


def first_compression(source) -> tuple:
    """source – шлях або файл JPEG. Повертає карту слідів, оцінку першої якості та впевненість у ній (0 – сліду немає)."""
    image = Image.open(source)
    second = np.array(image.quantization[0], np.float32).reshape(8, 8)
    image.draft("YCbCr", image.size)
    pixels = np.asarray(image.convert("YCbCr") if image.mode not in ("YCbCr", "L") else image)
    luma = pixels if pixels.ndim == 2 else pixels[..., 0]

    bins = np.abs(np.rint(cells_dct(luma) / second)).clip(max=MAX_BIN).astype(np.int32)
    shape, bins = bins.shape[:2], bins.reshape(-1, 8, 8)
    rng = np.random.default_rng(0)
    single = cells_dct(luma[4:, 4:]).reshape(-1, 8, 8)
    single = single + rng.normal(0, 0.3, single.shape).astype(np.float32)
    noise = rng.normal(0, ROUNDING, len(single)).astype(np.float32)

    score, tables = np.zeros(len(QUALITIES)), {}
    for u, v in np.ndindex(8, 8):
        observed = np.bincount(bins[:, u, v], minlength=MAX_BIN + 1)
        if u + v == 0 or observed[1:].sum() < 30:
            continue
        step2, values = second[u, v], single[:, u, v]
        once = histogram(np.rint(values / step2))
        for step1 in np.unique(FIRST_STEPS[:, u, v]):
            if step1 == 1:
                continue
            twice = histogram(np.rint((np.rint(values / step1) * step1 + noise) / step2))
            ratio = np.log((1 - OUTLIERS) * twice / once + OUTLIERS)
            score[FIRST_STEPS[:, u, v] == step1] += observed @ ratio
            ratio[MAX_BIN] = 0
            tables[u, v, step1] = ratio.astype(np.float32)
    best = int(score.argmax())
    trace = np.zeros(len(bins), np.float32)
    for (u, v, step1), ratio in tables.items():
        if FIRST_STEPS[best, u, v] == step1:
            trace += ratio[bins[:, u, v]]
    return trace.reshape(shape), int(QUALITIES[best]), float(max(score[best], 0) / len(bins))


def saved_quality(path: Path) -> int:
    """Якість останнього стиснення за таблицею квантування у файлі."""
    table = np.array(Image.open(path).quantization[0]).reshape(8, 8)
    return min(range(50, 101), key=lambda q: np.abs(quantization(q) - table).sum())
