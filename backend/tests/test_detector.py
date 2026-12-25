"""Справжня модель на файлах із тестової вибірки."""
import json
import shutil
from pathlib import Path

import pytest

from app.config import ROOT
from app.detector import MODELS, Detector, check_image

SAMPLES = ROOT / "contracts" / "samples"
read = lambda name: (SAMPLES / f"{name}.jpg").read_bytes()


@pytest.fixture(scope="module")
def detector():
    return Detector()


def test_original_is_clean(detector):
    verdict = detector.analyse(read("test_original"))
    assert not verdict.tampered and verdict.details["regions"] == []


def test_changed_name_is_found_in_the_right_place(detector):
    verdict = detector.analyse(read("test_name_replace"))
    assert verdict.tampered and verdict.score_bps > 9_000
    region = verdict.details["regions"][0]
    assert 300 < region["x"] < 500 and 250 < region["y"] < 420  # рядок із прізвищем
    shares = [factor["share"] for factor in verdict.details["factors"]]
    assert shares == sorted(shares, reverse=True) and 0.9 < sum(shares) <= 1.01


def test_same_file_gives_the_same_report(detector):
    reports = [detector.analyse(read("test_name_replace")).report(1, 1, "0x00") for _ in range(2)]
    assert reports[0] == reports[1] and json.loads(reports[0])["requestId"] == 1


def test_changed_model_file_is_refused(tmp_path):
    for path in filter(Path.is_file, MODELS.iterdir()):
        shutil.copy(path, tmp_path)
    with open(tmp_path / "boosting.pkl", "ab") as file:
        file.write(b"0")
    with pytest.raises(RuntimeError, match="змінено"):
        Detector(tmp_path)


def test_wrong_images_are_refused():
    with pytest.raises(ValueError, match="JPEG"):
        check_image((ROOT / "docs" / "figures" / "states.png").read_bytes())
    with pytest.raises(ValueError, match="пошкоджено"):
        check_image(read("test_original")[:5_000])
