"""Експеримент 7: якість бустингу залежно від кількості сертифікатів у навчанні. П'ять випадкових підвибірок на кожен обсяг."""
import json

import numpy as np

from common import ROOT, save

import boosting
import dataset
import scoring

SIZES, REPEATS = (160, 320, 640, 1280, 2550), 5


def main() -> None:
    images = dataset.prepare()
    options = json.loads((ROOT / "ml" / "results" / "results.json").read_text(encoding="utf8"))["boosting"]["options"]
    valid, test = (np.flatnonzero(images["part"] == part) for part in ("valid", "test"))
    label, certificate = images["label"].to_numpy(), images["certificate_id"].to_numpy()
    train, rows = images["part"] == "train", []
    everyone = np.unique(certificate[train])
    for size in SIZES:
        for repeat in range(REPEATS):
            chosen = np.random.default_rng([size, repeat]).choice(everyone, size, replace=False)
            index = np.flatnonzero(train & np.isin(certificate, chosen))
            model = boosting.fit(*boosting.sample(index, seed=repeat), **options)
            threshold = scoring.choose_threshold(label[valid], boosting.scores(boosting.predict(model, valid)))
            found = scoring.metrics(label[test], boosting.scores(boosting.predict(model, test)), threshold)
            rows.append({"certificates": size, "repeat": repeat, **found})
            print(size, repeat, round(found["roc_auc"], 4), round(found["f1"], 4), flush=True)
    save("data-size", rows)


if __name__ == "__main__":
    main()
