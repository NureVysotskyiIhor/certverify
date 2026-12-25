"""Експерименти 6 і 11: стійкість двох версій моделі до спотворень і навмисне ухилення від виявлення.

300 тестових сертифікатів (справжні скани та підробки) спотворено 16 способами, обидві версії оцінюють ті самі файли.
Зловмисник знає модель і подає той варіант підробки, який вона вважає найменш підозрілим.
Результат: results/robustness.npz (оцінки кожного файлу) та results/robustness.json (метрики). Потрібні ml/data і ml/models/v2.
"""
import json
import os
import pickle
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
import cv2
import numpy as np
import onnxruntime

from common import RESULTS, ROOT, save

import combine
import dataset
import inputs
import scoring
from distort import distort

CERTIFICATES = 300
VERSIONS = {"v1": ROOT / "ml" / "models", "v2": ROOT / "ml" / "models" / "v2"}
CONDITIONS = [("none", 0), ("save", 0), ("recompress", 90), ("recompress", 75), ("recompress", 60), ("noise", 2), ("noise", 5), ("noise", 10),
              ("scale", 0.9), ("scale", 0.7), ("scale", 0.5), ("shift", 4), ("blur", 0.6), ("blur", 1.0), ("contrast", 0.9), ("contrast", 0.7)]
CLEAR = 37  # дБ, PSNR: зміна майже непомітна
models = {}


def load_models() -> None:
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 1
    for name, folder in VERSIONS.items():
        models[name] = (json.loads((folder / "manifest.json").read_text(encoding="utf8")), pickle.loads((folder / "boosting.pkl").read_bytes()),
                        onnxruntime.InferenceSession(folder / "cnn.onnx", options, providers=["CPUExecutionProvider"]))


def evaluate(args) -> tuple:
    """Оцінки обох версій і PSNR для одного файлу за всіх умов."""
    index, path = args
    content = Path(path).read_bytes()
    image = cv2.imdecode(np.frombuffer(content, np.uint8), cv2.IMREAD_COLOR)
    scores, quality = np.empty((len(CONDITIONS), len(VERSIONS))), np.empty(len(CONDITIONS))
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "scan.jpg"
        for row, (kind, level) in enumerate(CONDITIONS):
            data = content if kind == "none" else distort(image, kind, level, np.random.default_rng([index, row]))
            file.write_bytes(data)
            quality[row] = min(99, cv2.PSNR(image, cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)))
            features, trace = dataset.describe(file)
            network_input = {"pixels": inputs.pixels(file)[None], "traces": inputs.context(trace, *features[0, 0, -3:])[None]}
            for column, (manifest, boosting, network) in enumerate(models.values()):
                blocks = boosting.predict_proba(features.reshape(-1, features.shape[-1]))[:, 1].reshape(features.shape[:2]).astype(np.float32)
                cells = network.run(None, network_input)[0][0, ..., 0]
                scores[row, column] = combine.probability(manifest["weights"], scoring.document_score(blocks), scoring.document_score(cells))
    return scores, quality


def main() -> None:
    images = dataset.table()
    images = images[(images["part"] == "test") & (images["certificate_id"] < images[images["part"] == "test"]["certificate_id"].min() + CERTIFICATES)]
    paths = [str(dataset.DATA / folder / "images" / name) for folder, name in zip(images["folder"], images["file"])]
    found = []
    with ProcessPoolExecutor(2, initializer=load_models) as pool:
        for item in pool.map(evaluate, enumerate(paths), chunksize=4):
            found.append(item)
            if len(found) % 50 == 0:
                print(len(found), "із", len(paths), flush=True)
    scores, quality = np.stack([s for s, _ in found]), np.stack([q for _, q in found])
    label, certificate = images["label"].to_numpy(), images["certificate_id"].to_numpy()
    np.savez_compressed(RESULTS / "robustness.npz", scores=scores, psnr=quality, label=label, certificate=certificate)
    summarize()


def summarize() -> None:
    data = np.load(RESULTS / "robustness.npz")
    scores, quality, label, certificate = (data[k] for k in ("scores", "psnr", "label", "certificate"))
    result = {"images": len(label), "forged": int(label.sum()), "versions": {}}
    for column, (version, folder) in enumerate(VERSIONS.items()):
        threshold = json.loads((folder / "manifest.json").read_text(encoding="utf8"))["threshold"]
        rows = []
        for row, (kind, level) in enumerate(CONDITIONS):
            score = scores[:, row, column]
            rows.append({"kind": kind, "level": level, "psnr": float(np.median(quality[:, row])), **scoring.metrics(label, score, threshold),
                         "interval": scoring.bootstrap(certificate, label, score, threshold)})
        forged = scores[label == 1][:, :, column]
        noticed = forged[:, 0] >= threshold
        best = forged[:, 1:].argmin(1)  # найвигідніший для зловмисника варіант
        hidden = noticed & (forged[:, 1:].min(1) < threshold)
        used = np.bincount(best[hidden], minlength=len(CONDITIONS) - 1)
        clear = np.where(quality[label == 1] >= CLEAR, forged, 1)  # лише варіанти, які людина не відрізнить від початкового файлу
        chosen = quality[label == 1][np.arange(len(forged)), best + 1]
        result["versions"][version] = {"threshold": threshold, "conditions": rows, "attack": {
            "noticed": int(noticed.sum()), "hidden": int(hidden.sum()), "recall_before": float(noticed.mean()),
            "recall_after": float((forged.min(1) >= threshold).mean()), "psnr": float(np.median(chosen[hidden])),
            "recall_after_clear": float(((clear.min(1) >= threshold) & noticed).mean()),
            "tricks": {f"{kind} {level:g}": int(count) for (kind, level), count in zip(CONDITIONS[1:], used) if count}}}
        print(version, {f"{r['kind']} {r['level']}": (round(r["f1"], 2), round(r["roc_auc"], 2), round(r["false_alarms"], 3)) for r in rows})
        print(result["versions"][version]["attack"])
    save("robustness", result)


if __name__ == "__main__":
    summarize() if sys.argv[1:] == ["summarize"] else main()
