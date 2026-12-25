"""Увесь конвеєр однією командою: дані, ознаки, базовий метод, дві моделі, фінальне оцінювання, файли для сервісу.

Запуск: python ml/src/train.py
Результати: ml/results/results.json, ml/models/, ml/models/MODEL_CARD.md. Графіки будує figures.py.
"""
import hashlib
import json
import pickle
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold

import boosting
import cnn
import combine
import dataset
import features
import scoring

ROOT = Path(__file__).resolve().parents[1]
RESULTS, MODELS = ROOT / "results", ROOT / "models"
NAME = "certverify-detector"
URI = "ml/models/MODEL_CARD.md"
CNN_OPTIONS = dict(epochs=18, rate=3e-3, width=16)


def ela_scores(images: pd.DataFrame) -> np.ndarray:
    """Базовий метод: найбільша похибка повторного стиснення відносно контрасту блоку."""
    target = dataset.CACHE / "ela.npy"
    if not target.exists():
        paths = [dataset.DATA / folder / "images" / name for folder, name in zip(images["folder"], images["file"])]
        with dataset.ProcessPoolExecutor(2) as pool:
            np.save(target, [row["ela_ratio_max"] for row in pool.map(features.extract, paths, chunksize=20)])
    return np.load(target)


def folds(images: pd.DataFrame, options: dict) -> list:
    """П'ять фолдів за сертифікатами: наскільки результат залежить від розбиття."""
    rows = np.flatnonzero(images["part"] != "test")
    found = []
    for train, check in GroupKFold(5, shuffle=True, random_state=0).split(rows, groups=images["certificate_id"].to_numpy()[rows]):
        model = boosting.fit(*boosting.sample(rows[train]), **options)
        score, label = boosting.scores(boosting.predict(model, rows[check])), images["label"].to_numpy()[rows[check]]
        found.append(scoring.metrics(label, score, scoring.choose_threshold(label, score)))
        print("фолд", {k: round(v, 3) for k, v in found[-1].items()}, flush=True)
    return found


def curve(images: pd.DataFrame, options: dict) -> list:
    """Крива навчання: якість залежно від кількості сертифікатів."""
    valid = np.flatnonzero(images["part"] == "valid")
    label, found = images["label"].to_numpy()[valid], []
    for count in (160, 320, 640, 1280, dataset.TRAIN_CERTIFICATES):
        rows = np.flatnonzero((images["part"] == "train") & (images["certificate_id"] < count))
        model = boosting.fit(*boosting.sample(rows), **options)
        found.append({"certificates": count, "train": scoring.metrics(images["label"].to_numpy()[rows[:600]], boosting.scores(boosting.predict(model, rows[:600])), 0.5)["roc_auc"],
                      "valid": scoring.metrics(label, boosting.scores(boosting.predict(model, valid)), 0.5)["roc_auc"]})
        print(found[-1], flush=True)
    return found


def localization(maps: np.ndarray, truth: np.ndarray, label: np.ndarray, score: np.ndarray, threshold: float, level: float) -> dict:
    """IoU ділянки: окремо для всіх підробок і лише для тих, які модель помітила."""
    values = np.array([scoring.iou(scoring.smooth(m) >= level, t > 0.5) for m, t in zip(maps, truth)])
    forged, found = label == 1, (label == 1) & (score >= threshold)
    return {"iou_all": float(values[forged].mean()), "iou_found": float(values[found].mean())}


def best_level(maps, truth, label) -> float:
    """Рівень, за яким карта ймовірностей перетворюється на ділянку. Вибирається на валідаційній вибірці."""
    forged = np.flatnonzero(label == 1)
    return float(max(np.linspace(0.1, 0.9, 17), key=lambda level: np.mean(
        [scoring.iou(scoring.smooth(maps[i]) >= level, truth[i] > 0.5) for i in forged])))


def evaluate(name, images, valid_score, test_score, extra=None) -> dict:
    valid, test = images[images["part"] == "valid"], images[images["part"] == "test"]
    threshold = scoring.choose_threshold(valid["label"], valid_score)
    result = {"threshold": threshold, "valid": scoring.metrics(valid["label"], valid_score, threshold),
              "test": scoring.metrics(test["label"], test_score, threshold),
              "interval": scoring.bootstrap(test["certificate_id"], test["label"], test_score, threshold), **(extra or {})}
    print(name, {k: round(v, 3) for k, v in result["test"].items()}, flush=True)
    return result


def sha256(path: Path) -> str:
    return "0x" + hashlib.sha256(path.read_bytes()).hexdigest()


def publish(results: dict, folder: Path = MODELS, name: str = NAME, uri: str = URI, note: str = "") -> None:
    """Маніфест: від нього рахується хеш, який реєструється в контракті. Картка моделі: для людей."""
    both = results["both"]
    manifest = {"files": {file: sha256(folder / file) for file in ("boosting.pkl", "cnn.onnx")},
                "weights": both["weights"], "threshold": both["threshold"], "level": both["level"], "uri": uri,
                "card": {"name": name, "metrics": {k: round(v, 4) for k, v in both["test"].items()}, "iou": round(both["iou_all"], 4)}}
    manifest["hash"] = combine.manifest_hash(manifest)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    (folder / "MODEL_CARD.md").write_text(card(results, manifest, name, note), encoding="utf8")


def card(results: dict, manifest: dict, name: str, note: str) -> str:
    both, split = results["both"], results["split"]
    value = lambda key: "{:.3f} ({:.3f}–{:.3f})".format(both["test"][key], *both["interval"][key]).replace(".", ",")
    rows = "\n".join(f"| {title} | {value(key)} |" for title, key in (
        ("F1", "f1"), ("Precision", "precision"), ("Recall", "recall"), ("ROC-AUC", "roc_auc"), ("PR-AUC", "pr_auc"), ("Частка хибних тривог", "false_alarms")))
    return f"""# Картка моделі {name}

Хеш версії: `{manifest["hash"]}`

## Що робить
Отримує скан сертифіката у форматі JPEG і повертає ймовірність того, що його редагували, та змінені ділянки.
Складається з градієнтного бустингу на ознаках блоків і згорткової мережі; оцінки поєднує логістична регресія.

## Дані
Штучні сертифікати шести вигаданих закладів, сім типів правок. Навчання: {split["train"]["certificates"]} сертифікатів,
валідація: {split["valid"]["certificates"]}, тест: {split["test"]["certificates"]} (створено окремо, у навчанні та виборі параметрів не використано).{" " + note if note else ""}

## Якість на тестовій вибірці, у дужках 95 % довірчий інтервал
| Метрика | Значення |
|---|---|
{rows}
| Середній IoU ділянки за всіма підробками | {both["iou_all"]:.3f} |

## Для чого можна використовувати
Підказка роботодавцю, коли хеш скана не збігся з виданим: на що звернути увагу і чи варто просити оригінал.

## Для чого не можна
- Підтверджувати справжність: відповідь «слідів правки не знайдено» цього не означає.
- Відмовляти людині лише на підставі рішення моделі.
- Перевіряти фотографії, PNG, PDF та скани, які після правки зменшили, повернули або обрізали.

## Обмеження
- Якість на справжніх підробках невідома: навчання і тест проведено на штучних.
- Якщо останнє стиснення сильніше за перше, слід першого стирається і якість падає.
- Дрібні правки, як-от одна скопійована цифра, знаходяться гірше за великі.
""".replace("| Середній IoU ділянки за всіма підробками | 0.", "| Середній IoU ділянки за всіма підробками | 0,")


def main() -> None:
    RESULTS.mkdir(exist_ok=True)
    MODELS.mkdir(exist_ok=True)
    images = dataset.prepare()
    valid, test = (np.flatnonzero(images["part"] == part) for part in ("valid", "test"))
    label = images["label"].to_numpy()
    results, scores = {}, {}

    ela = ela_scores(images)
    scores["ela"] = ela[valid], ela[test]
    results["ela"] = evaluate("ela", images, *scores["ela"])

    path = RESULTS / "boosting_search.json"
    found = json.loads(path.read_text()) if path.exists() else boosting.search(images)
    path.write_text(json.dumps(found, indent=2), encoding="utf8")
    options = {k: max(found, key=lambda r: r["roc_auc"])[k] for k in ("learning_rate", "max_leaf_nodes", "min_samples_leaf")}
    print("найкращі параметри:", options)
    start = time.perf_counter()
    model = boosting.fit(*boosting.sample(np.flatnonzero(images["part"] == "train")), **options)
    seconds = time.perf_counter() - start
    with open(MODELS / "boosting.pkl", "wb") as file:
        pickle.dump(model, file)
    maps = {"boosting": (boosting.predict(model, valid), boosting.predict(model, test))}

    log_path = RESULTS / "cnn_log.json"
    if not (MODELS / "cnn.keras").exists():
        log = []
        cnn.train(images, path=MODELS / "cnn.keras", log=log, **CNN_OPTIONS)
        log_path.write_text(json.dumps(log, indent=2), encoding="utf8")
    log = json.loads(log_path.read_text())
    network = cnn.keras.models.load_model(MODELS / "cnn.keras", compile=False)
    cnn.cache_pixels(images)
    maps["cnn"] = cnn.predict(network, valid), cnn.predict(network, test)

    truth = {"boosting": dataset.load("share"), "cnn": dataset.load("cells")}
    spent = {"boosting": seconds, "cnn": sum(entry["seconds"] for entry in log)}
    for name, (on_valid, on_test) in maps.items():
        scores[name] = boosting.scores(on_valid), boosting.scores(on_test)
        threshold = scoring.choose_threshold(label[valid], scores[name][0])
        level = best_level(on_valid, truth[name][valid], label[valid])
        extra = {"level": level, "train_seconds": spent[name],
                 **localization(on_test, truth[name][test], label[test], scores[name][1], threshold, level)}
        results[name] = evaluate(name, images, *scores[name], extra)
    results["boosting"]["options"], results["cnn"]["options"] = options, CNN_OPTIONS
    results["cnn"]["parameters"], results["boosting"]["trees"] = network.count_params(), int(model.n_iter_)
    # Поєднання моделей. Ваги, поріг і рівень вибрано на валідаційній вибірці, тест використано лише для підсумку
    pairs = [(scores["boosting"][i], scores["cnn"][i]) for i in (0, 1)]
    weights = combine.fit(label[valid], *pairs[0])
    scores["both"] = tuple(combine.probability(weights, *pair) for pair in pairs)
    threshold = scoring.choose_threshold(label[valid], scores["both"][0])
    level = results["cnn"]["level"]
    results["both"] = evaluate("both", images, *scores["both"], {
        "weights": weights, "level": level, "train_seconds": seconds + spent["cnn"],
        **localization(maps["cnn"][1], truth["cnn"][test], label[test], scores["both"][1], threshold, level)})
    results["folds"], results["curve"] = folds(images, options), curve(images, options)
    for name in ("boosting.pkl", "cnn.keras"):
        results[name.split(".")[0]].update(bytes=(MODELS / name).stat().st_size, sha256=sha256(MODELS / name))

    results["split"] = {part: {"certificates": int(g["certificate_id"].nunique()), "images": len(g), "forged": int(g["label"].sum())}
                        for part, g in images.groupby("part")}
    cnn.export(network, MODELS / "cnn.onnx")
    publish(results)
    (RESULTS / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf8")
    np.savez_compressed(RESULTS / "scores.npz", **{f"{n}_{p}": s for n, pair in scores.items() for p, s in zip(("valid", "test"), pair)})
    np.savez_compressed(dataset.CACHE / "maps.npz", **{f"{n}_{p}": m.astype(np.float16) for n, pair in maps.items() for p, m in zip(("valid", "test"), pair)})


if __name__ == "__main__":
    main()
