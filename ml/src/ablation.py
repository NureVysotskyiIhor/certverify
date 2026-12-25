"""Що дає слід першого стиснення: точність оцінки першої якості та якість бустингу з цими ознаками і без них."""
import json

import numpy as np

import boosting
import dataset
import scoring
from train import RESULTS

if __name__ == "__main__":
    images = dataset.prepare()
    train, valid = (np.flatnonzero(images["part"] == part) for part in ("train", "valid"))
    label, table = images["label"].to_numpy()[valid], images.iloc[valid]
    estimate = np.array([float(dataset.load("features")[row, 0, 0, dataset.FEATURES.index("first_quality")]) for row in valid])
    exact, weaker = estimate == table["scan_quality"].to_numpy(), (table["saved_quality"] > table["scan_quality"]).to_numpy()
    result = {"first_quality": {"weaker": float(exact[weaker].mean()), "stronger": float(exact[~weaker].mean())}}
    options = json.loads((RESULTS / "results.json").read_text(encoding="utf8"))["boosting"]["options"]
    for name, columns in (("without", np.arange(len(dataset.LOCAL))), ("with", np.arange(len(dataset.FEATURES)))):
        model = boosting.fit(*boosting.sample(train, columns), **options)
        score = boosting.scores(boosting.predict(model, valid, columns))
        result[name] = scoring.metrics(label, score, scoring.choose_threshold(label, score))
    (RESULTS / "ablation.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=1))
