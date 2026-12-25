"""Модель 2: невелика згорткова мережа, яка для кожної клітинки 8×8 дає ймовірність правки.

Вхід 1 – яскравість і високочастотний залишок: мережа сама шукає відмінності шуму та різкості.
Вхід 2 – карта слідів першого стиснення та дані про якість, однакові для всього аркуша.
"""
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
import numpy as np
import tensorflow as tf
from sklearn.metrics import roc_auc_score
from tensorflow import keras
from tensorflow.keras import layers

import dataset
import scoring
from inputs import context, pixels

HEIGHT, WIDTH, CELL = 872, 1240, 8  # розмір аркуша, кратний клітинці
CROP = (32, 48)  # фрагмент для навчання в клітинках: 256×384 пікселі
SEED = 0
CHECK_EVERY = 3  # перевірка на цілих аркушах довга, тому не щоепохи


def _packed(args) -> np.ndarray:
    folder, name = args
    return pack(dataset.DATA / folder / "images" / name)


def pack(path) -> np.ndarray:
    values = pixels(path)
    return np.rint(values * [127, 31]).astype(np.int8)


def cache_pixels(images, workers: int = 2) -> None:
    """Зберігає входи мережі, щоб не рахувати їх щоепохи."""
    path = dataset.CACHE / "pixels.npy"
    if path.exists() and len(np.load(path, mmap_mode="r")) == len(images):
        return
    store = np.lib.format.open_memmap(path, "w+", np.int8, (len(images), HEIGHT, WIDTH, 2))
    with ProcessPoolExecutor(workers) as pool:
        for index, values in enumerate(pool.map(_packed, zip(images["folder"], images["file"]), chunksize=16)):
            store[index] = values
    store.flush()


def unpack(values: np.ndarray) -> np.ndarray:
    return values.astype(np.float32) / np.float32([127, 31])


def build(width: int = 16, trace_channels: int = 4) -> keras.Model:
    image = keras.Input((None, None, 2), name="pixels")
    extra = keras.Input((None, None, trace_channels), name="traces")

    def conv(x, filters, stride=1, dilation=1, size=3):
        x = layers.Conv2D(filters, size, strides=stride, dilation_rate=dilation, padding="same", use_bias=False)(x)
        return layers.ReLU()(layers.BatchNormalization()(x))

    x = conv(conv(image, width * 3 // 2, 2, size=4), width * 3 // 2)
    x = conv(conv(x, width * 2, 2), width * 2)
    x = conv(x, width * 3, 2)
    y = conv(conv(extra, width), width)
    x = conv(layers.Concatenate()([x, y]), width * 3)
    for dilation in (2, 4, 1):
        x = layers.Add()([x, conv(x, width * 3, dilation=dilation)])
    x = layers.Conv2D(1, 1, bias_initializer=keras.initializers.Constant(-3.0), dtype="float32")(x)
    return keras.Model([image, extra], layers.Activation("sigmoid", name="map")(x))


def loss(truth, predicted):
    """Перехресна ентропія, де змінені клітинки важать більше, і втрата Дайса."""
    predicted = tf.clip_by_value(predicted, 1e-6, 1 - 1e-6)
    entropy = -tf.reduce_mean(6 * truth * tf.math.log(predicted) + (1 - truth) * tf.math.log(1 - predicted))
    overlap = 2 * tf.reduce_sum(truth * predicted) + 1
    return entropy + 0.3 * (1 - overlap / (tf.reduce_sum(truth) + tf.reduce_sum(predicted) + 1))


def scalars(row: int) -> np.ndarray:
    """Впевненість у сліді, перша і остання якість."""
    return np.asarray(dataset.load("features")[row, 0, 0, -3:], np.float32)


def crops(images, rows, rng):
    """Один випадковий фрагмент з кожного зображення. Для підробок – здебільшого навколо правки."""
    traces_, cells, stored = dataset.load("trace"), dataset.load("cells"), dataset.load("pixels")
    for row in rng.permutation(rows):
        item = images.iloc[row]
        truth = (np.asarray(cells[row]) > 0.5).astype(np.float32)
        rows_, columns = truth.shape
        if item["label"] and rng.random() < 0.85 and truth.any():
            ys, xs = np.nonzero(truth)
            pick = rng.integers(len(ys))
            top, left = ys[pick] - rng.integers(CROP[0]), xs[pick] - rng.integers(CROP[1])
        else:
            top, left = rng.integers(rows_ - CROP[0] + 1), rng.integers(columns - CROP[1] + 1)
        top, left = int(np.clip(top, 0, rows_ - CROP[0])), int(np.clip(left, 0, columns - CROP[1]))
        part = np.s_[top:top + CROP[0], left:left + CROP[1]]
        big = np.s_[top * CELL:(top + CROP[0]) * CELL, left * CELL:(left + CROP[1]) * CELL]
        picture = unpack(stored[row][big])
        extra = context(np.asarray(traces_[row], np.float32), *scalars(row))[part]
        yield (picture, extra), truth[part][..., None]


def batches(images, rows, seed: int, size: int = 8) -> tf.data.Dataset:
    signature = ((tf.TensorSpec((CROP[0] * CELL, CROP[1] * CELL, 2)), tf.TensorSpec((*CROP, 4))), tf.TensorSpec((*CROP, 1)))
    data = tf.data.Dataset.from_generator(lambda: crops(images, rows, np.random.default_rng(seed)), output_signature=signature)
    return data.batch(size, drop_remainder=True).prefetch(4)


def predict(model, rows) -> np.ndarray:
    traces_, stored = dataset.load("trace"), dataset.load("pixels")
    result = np.empty((len(rows), HEIGHT // CELL, WIDTH // CELL), np.float32)
    run = tf.function(lambda a, b: model([a, b], training=False), reduce_retracing=True)
    for index, row in enumerate(rows):
        picture = unpack(stored[row])
        extra = context(np.asarray(traces_[row], np.float32), *scalars(row))
        result[index] = run(picture[None], extra[None])[0, ..., 0]
    return result


def train(images, epochs: int, rate: float, width: int, path, log: list, start_from=None) -> keras.Model:
    """Навчання зі зменшенням кроку за косинусом. Зберігається епоха з найкращим результатом на валідації.

    start_from – файл мережі, яку потрібно донавчити."""
    keras.utils.set_random_seed(SEED)
    rows = np.flatnonzero(images["part"] == "train")
    valid = np.flatnonzero(images["part"] == "valid")
    if start_from is None:
        cache_pixels(images)
    label = images["label"].to_numpy()[valid]
    model = keras.models.load_model(start_from, compile=False) if start_from else build(width)
    steps = len(rows) // 8 * epochs
    schedule = keras.optimizers.schedules.CosineDecay(rate / 10, steps - 300, warmup_target=rate, warmup_steps=300)
    model.compile(keras.optimizers.AdamW(schedule, weight_decay=1e-3), loss=loss)
    fixed = batches(images, valid, 1).cache()
    best = 0
    for epoch in range(epochs):
        start = time.perf_counter()
        history = model.fit(batches(images, rows, SEED + epoch), verbose=0)
        entry = {"epoch": epoch + 1, "loss": float(history.history["loss"][0]), "valid_loss": float(model.evaluate(fixed, verbose=0)),
                 "seconds": time.perf_counter() - start}
        if epoch % CHECK_EVERY == CHECK_EVERY - 1 or epoch == epochs - 1:
            entry["valid_roc_auc"] = float(roc_auc_score(label, [scoring.document_score(m) for m in predict(model, valid)]))
        log.append(entry)
        print(json.dumps({k: round(v, 4) for k, v in entry.items()}), flush=True)
        if entry.get("valid_roc_auc", 0) > best:
            best = entry["valid_roc_auc"]
            model.save(path)
    return keras.models.load_model(path, compile=False)


def export(model: keras.Model, path) -> None:
    """Зберігає мережу у форматі ONNX: серверу не потрібен TensorFlow."""
    import tf2onnx
    signature = [tf.TensorSpec((1, None, None, 2), tf.float32, name="pixels"), tf.TensorSpec((1, None, None, 4), tf.float32, name="traces")]
    call = tf.function(lambda pixels, traces: tf.identity(model([pixels, traces], training=False), "map"), signature, autograph=False)
    tf2onnx.convert.from_function(call, signature, opset=17, output_path=str(path))
