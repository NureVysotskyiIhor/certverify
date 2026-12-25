"""Входи згорткової мережі. Окремо від cnn.py, щоб сервер не залежав від TensorFlow."""
import cv2
import numpy as np

CELL = 8


def pixels(path) -> np.ndarray:
    """Яскравість від –1 до 1 і залишок після розмиття, поділений на типовий для аркуша шум."""
    gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    height, width = (size // CELL * CELL for size in gray.shape)
    gray = gray[:height, :width].astype(np.float32)
    residual = gray - cv2.GaussianBlur(gray, (0, 0), 1.2)
    noise = np.median(np.abs(residual)) + 0.2
    return np.stack([gray / 127.5 - 1, np.clip(residual / (4 * noise), -4, 4)], -1)


def context(trace: np.ndarray, confidence: float, first: float, last: float) -> np.ndarray:
    whole = np.broadcast_to(np.float32([min(confidence, 10) / 5, (first - 82) / 13, (last - 82) / 13]), (*trace.shape, 3))
    return np.concatenate([np.clip(trace, -20, 20)[..., None].astype(np.float32) / 8, whole], -1)
