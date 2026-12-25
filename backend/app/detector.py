"""Модель у роботі: скан → ймовірність правки, змінені ділянки, чинники рішення.

Ознаки рахує той самий код, що й під час навчання (ml/src), тому навчання і робота не розходяться.
"""
import hashlib
import io
import json
import math
import os
import pickle
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import onnxruntime
from PIL import Image, UnidentifiedImageError

from .config import ROOT

sys.path.insert(0, str(ROOT / "ml" / "src"))
import combine  # noqa: E402
import dataset  # noqa: E402
import inputs  # noqa: E402
import scoring  # noqa: E402

MODELS = ROOT / os.environ.get("MODEL_DIR", "ml/models")  # друга версія: ml/models/v2
MIN_SIDE, MAX_SIDE = 400, 4000


@dataclass(frozen=True)
class Verdict:
    tampered: bool
    score_bps: int
    details: dict

    def report(self, request_id: int, version: int, input_hash: str) -> str:
        """Текст звіту. Саме від нього рахується reportHash."""
        return json.dumps({"requestId": request_id, "modelVersion": version, "inputHash": input_hash,
                           "tampered": self.tampered, **self.details}, ensure_ascii=False, sort_keys=True)


def check_image(content: bytes) -> None:
    """Відхиляє все, що модель не може проаналізувати."""
    try:
        with Image.open(io.BytesIO(content)) as image:
            kind, size = image.format, image.size
            if kind != "JPEG":
                raise ValueError("Потрібен файл JPEG: модель шукає сліди саме цього стиснення")
            if min(size) < MIN_SIDE or max(size) > MAX_SIDE:
                raise ValueError(f"Сторони зображення мають бути від {MIN_SIDE} до {MAX_SIDE} пікселів")
            image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError("Файл пошкоджено або це не зображення") from error


def sha256(data: bytes) -> str:
    return "0x" + hashlib.sha256(data).hexdigest()


# Групи ознак, якими пояснюється рішення: назва, ознаки, пояснення
FACTORS = [
    ("Слід першого стиснення", ["trace_mean", "trace_negative", "trace_lowest", "rel_trace"],
     "Коефіцієнти JPEG на ділянці розподілені інакше, ніж на решті аркуша."),
    ("Похибка повторного стиснення", [n for n in dataset.LOCAL if "ghost" in n],
     "Після ще одного стиснення ця ділянка змінюється не так, як подібні ділянки аркуша."),
    ("Шум", ["rel_median_noise", "rel_blur_noise", "rel_flat"], "Зернистість ділянки відрізняється від шуму сканера навколо."),
    ("Різкість", ["rel_sharpness"], "Контури літер різкіші або м'якші, ніж у решти тексту."),
    ("Колір", ["rel_chroma_blue", "rel_chroma_red"], "Кольоровий шум ділянки відрізняється від решти аркуша."),
]


class Detector:
    """Дві моделі разом: бустинг і згорткова мережа. Хеш моделі рахується від маніфесту, у якому записано хеші файлів."""

    def __init__(self, folder: Path = MODELS):
        text = (folder / "manifest.json").read_bytes()
        self.manifest = json.loads(text)
        for name, expected in self.manifest["files"].items():
            if sha256((folder / name).read_bytes()) != expected:
                raise RuntimeError(f"Файл моделі {name} змінено: хеш не збігається з маніфестом")
        self.model_hash = self.manifest["hash"]
        if combine.manifest_hash(self.manifest) != self.model_hash:
            raise RuntimeError("Маніфест моделі змінено")
        with open(folder / "boosting.pkl", "rb") as file:  # власний файл, хеш якого щойно перевірено
            self.boosting = pickle.load(file)
        self.network = onnxruntime.InferenceSession(folder / "cnn.onnx", providers=["CPUExecutionProvider"])

    def _boosting(self, features: np.ndarray) -> np.ndarray:
        flat = self.boosting.predict_proba(features.reshape(-1, features.shape[-1]))[:, 1]
        return flat.reshape(features.shape[:2]).astype(np.float32)

    def _factors(self, features: np.ndarray, probability: np.ndarray) -> list:
        """Значення Шепли (SHAP) для п'яти груп ознак у найпідозрілішій ділянці.

        Порівнюємо ділянку зі звичайними для цього аркуша значеннями. Груп п'ять, тому всі 32 поєднання
        перебираються точно, без наближень. Сума внесків дорівнює різниці логарифмів шансів.
        """
        row, column = np.unravel_index(scoring.smooth(probability).argmax(), probability.shape)
        part = features[max(0, row - 1):row + 2, max(0, column - 1):column + 2]
        contrast = features[..., 0]
        similar = np.abs(contrast - np.median(part[..., 0])) < 10
        usual = np.median(features[similar], axis=0) if similar.sum() > 20 else np.median(features, axis=(0, 1))
        columns = [[dataset.FEATURES.index(n) for n in names] for _, names, _ in FACTORS]
        count = len(FACTORS)
        cases = np.repeat(part[None], 2 ** count, axis=0)
        for case, group in np.ndindex(2 ** count, count):
            if not case >> group & 1:  # групи, якої немає в поєднанні, замінюємо звичайними значеннями
                cases[case][..., columns[group]] = usual[columns[group]]
        value = combine.logit(self.boosting.predict_proba(cases.reshape(-1, cases.shape[-1]))[:, 1]).reshape(len(cases), -1).mean(1)
        weight = [math.factorial(size) * math.factorial(count - size - 1) / math.factorial(count) for size in range(count)]
        shares = [sum(weight[case.bit_count()] * (value[case | 1 << group] - value[case]) for case in range(2 ** count) if not case >> group & 1)
                  for group in range(count)]
        total = sum(max(0.0, share) for share in shares)
        found = [{"name": name, "share": round(float(share / total), 3), "text": text}
                 for (name, _, text), share in zip(FACTORS, shares) if share > 0.03 * total] if total else []
        return sorted(found, key=lambda f: -f["share"])

    def _regions(self, probability: np.ndarray) -> list:
        """Прямокутники навколо ділянок, де ймовірність вища за рівень із маніфесту."""
        smooth = scoring.smooth(probability)
        count, _, boxes, _ = cv2.connectedComponentsWithStats((smooth >= self.manifest["level"]).astype(np.uint8))
        found = []
        for x, y, width, height, cells in boxes[1:count]:
            if cells >= 3:
                found.append({"x": int(x * 8), "y": int(y * 8), "width": int(width * 8), "height": int(height * 8),
                              "score": round(float(smooth[y:y + height, x:x + width].max()), 3)})
        return sorted(found, key=lambda r: -r["score"])[:10]

    def analyse(self, content: bytes) -> Verdict:
        check_image(content)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "scan.jpg"
            path.write_bytes(content)
            features, trace = dataset.describe(path)
            pixels = inputs.pixels(path)
        first = self._boosting(features)
        extra = inputs.context(trace, *features[0, 0, -3:])
        second = self.network.run(None, {"pixels": pixels[None], "traces": extra[None]})[0][0, ..., 0]
        score = combine.probability(self.manifest["weights"], scoring.document_score(first), scoring.document_score(second))
        tampered = score >= self.manifest["threshold"]
        confident = float(features[0, 0, -3]) > 0.5
        return Verdict(tampered, round(score * 10_000), {
            "model": self.model_hash, "score": round(score, 4), "threshold": round(self.manifest["threshold"], 4),
            "regions": self._regions(second) if tampered else [], "factors": self._factors(features, first) if tampered else [],
            "firstQuality": int(features[0, 0, -2]) if confident else None, "lastQuality": int(features[0, 0, -1]),
            "width": pixels.shape[1], "height": pixels.shape[0]})
