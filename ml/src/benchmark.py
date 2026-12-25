"""Час одного передбачення на процесорі: від файлу до оцінки документа. Запуск: python ml/src/benchmark.py"""
import json
import pickle
import time
from pathlib import Path

import numpy as np
import onnxruntime

import dataset
import features
import inputs

ROOT = Path(__file__).resolve().parents[1]
REPEATS = 40

if __name__ == "__main__":
    images = dataset.table()
    files = images[images["part"] == "test"].head(REPEATS)
    boosting = pickle.loads((ROOT / "models" / "boosting.pkl").read_bytes())
    network = onnxruntime.InferenceSession(ROOT / "models" / "cnn.onnx", providers=["CPUExecutionProvider"])
    spent = {name: [] for name in ("ela", "boosting", "cnn", "both")}
    for folder, name in zip(files["folder"], files["file"]):
        path = dataset.DATA / folder / "images" / name
        start = time.perf_counter()
        features.extract(path)
        ela = time.perf_counter()
        values, trace = dataset.describe(path)
        described = time.perf_counter()
        boosting.predict_proba(values.reshape(-1, values.shape[-1]))
        boosted = time.perf_counter()
        network.run(None, {"pixels": inputs.pixels(path)[None], "traces": inputs.context(trace, *values[0, 0, -3:])[None]})
        done = time.perf_counter()
        spent["ela"].append(ela - start)
        spent["boosting"].append(boosted - ela)
        spent["cnn"].append(described - ela + done - boosted)
        spent["both"].append(done - ela)
    result = {name: {"median": float(np.median(v)), "p95": float(np.percentile(v, 95))} for name, v in spent.items()}
    (ROOT / "results" / "latency.json").write_text(json.dumps(result, indent=2))
    print(result)
