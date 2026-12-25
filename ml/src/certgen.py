"""Генератор навчального набору: сертифікати за шістьма шаблонами та їхні підробки семи типів.

Кожен сертифікат проходить імітацію сканування і зберігається у JPEG двічі: перший раз – сканером,
другий – після пересилання. Підробка робиться між цими збереженнями. Оригінали теж зберігаються двічі,
тому модель не може відрізнити класи лише за кількістю стиснень.

Запуск: python ml/src/certgen.py --count 3000 --out ml/data
"""
import argparse
import csv
import math
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1240, 877  # A4 альбомна, близько 106 dpi
FONTS = Path(__file__).resolve().parents[1] / "fonts"
FORGERY_TYPES = ["grade_replace", "name_replace", "date_replace", "digit_copy_move",
                 "seal_splice", "signature_splice", "field_erase"]

LAST = ["Гнатенко", "Дорошук", "Захарчин", "Ільчишин", "Ковтун", "Лебедин", "Марчак", "Нестерчук", "Олійничин",
        "Паламар", "Романець", "Савчин", "Тимчук", "Федорчак", "Хоменчук", "Чорнобай", "Шевчишин", "Яремчин"]
FIRST = [("Олена", "Ігорівна"), ("Марія", "Петрівна"), ("Анна", "Сергіївна"), ("Софія", "Андріївна"),
         ("Дмитро", "Олегович"), ("Андрій", "Іванович"), ("Максим", "Юрійович"), ("Тарас", "Богданович"),
         ("Юлія", "Василівна"), ("Назар", "Романович"), ("Ірина", "Павлівна"), ("Артем", "Вікторович")]
PROGRAMS = ["Основи програмування", "Аналіз даних", "Кібербезпека", "Веброзробка", "Бази даних", "Комп'ютерні мережі",
            "Тестування програмного забезпечення", "Машинне навчання", "Проєктний менеджмент", "Технічна англійська"]
MONTHS = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня", "вересня", "жовтня",
          "листопада", "грудня"]


@dataclass(frozen=True)
class Template:
    institution: str
    title: str
    font: str
    bold: str
    ink: tuple
    accent: tuple
    paper: tuple
    border: str
    align: str  # center або left
    seal: tuple  # центр печатки
    sign: tuple  # лівий верхній кут підпису


TEMPLATES = [
    Template("Приморський інститут цифрових технологій", "СЕРТИФІКАТ", "LiberationSerif-Regular", "LiberationSerif-Bold",
             (30, 30, 40), (28, 62, 120), (253, 252, 247), "double", "center", (960, 700), (250, 680)),
    Template("Академія прикладної інформатики", "СВІДОЦТВО", "LiberationSans-Regular", "LiberationSans-Bold",
             (35, 35, 35), (0, 105, 92), (255, 255, 255), "band", "left", (1000, 660), (110, 700)),
    Template("Карпатський центр професійної освіти", "ДИПЛОМ", "DejaVuSerif", "DejaVuSerif-Bold",
             (45, 30, 20), (130, 40, 40), (252, 246, 232), "corners", "center", (300, 690), (820, 690)),
    Template("Відкрита школа інженерії", "СЕРТИФІКАТ", "DejaVuSans", "LiberationSans-Bold",
             (25, 25, 60), (90, 60, 140), (250, 250, 255), "single", "left", (980, 250), (760, 700)),
    Template("Слобожанський університет технологій", "ДОВІДКА ПРО НАВЧАННЯ", "LiberationSerif-Regular", "LiberationSerif-Bold",
             (20, 20, 20), (90, 90, 90), (255, 255, 255), "none", "left", (900, 690), (110, 690)),
    Template("Дніпровська бізнес-академія", "СЕРТИФІКАТ", "LiberationSerif-Italic", "LiberationSans-Bold",
             (40, 40, 40), (170, 120, 20), (255, 253, 245), "double", "center", (620, 730), (900, 690)),
]


@dataclass
class Text:
    """Рядок на бланку: вміст, шрифт і прямокутник кожного символу."""
    value: str
    font: str
    size: int
    chars: list = field(default_factory=list)

    @property
    def box(self) -> tuple:
        xs = [c[0] for c in self.chars] + [c[2] for c in self.chars]
        ys = [c[1] for c in self.chars] + [c[3] for c in self.chars]
        return min(xs), min(ys), max(xs), max(ys)


@dataclass
class Scan:
    """Перше збереження сканером і все, що потрібно підроблювачу."""
    image: np.ndarray
    template: Template
    fields: dict
    boxes: dict  # печатка і підпис
    matrix: np.ndarray
    angle: float
    quality: int


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / f"{name}.ttf"), size)


def put_text(draw, value, name, size, y, template, color, x=None) -> Text:
    face = font(name, size)
    if x is None:
        x = (WIDTH - face.getlength(value)) / 2 if template.align == "center" else 110
    draw.text((x, y), value, font=face, fill=color)
    text = Text(value, name, size)
    ascent, descent = face.getmetrics()
    for i, char in enumerate(value):
        left = x + face.getlength(value[:i])
        text.chars.append((left, y, left + face.getlength(char), y + ascent + descent))
    return text


def draw_border(draw, template):
    accent = template.accent
    if template.border in ("double", "single"):
        draw.rectangle((30, 30, WIDTH - 30, HEIGHT - 30), outline=accent, width=6)
    if template.border == "double":
        draw.rectangle((44, 44, WIDTH - 44, HEIGHT - 44), outline=accent, width=2)
    if template.border == "band":
        draw.rectangle((0, 0, 50, HEIGHT), fill=accent)
    if template.border == "corners":
        for x, y, dx, dy in ((35, 35, 1, 1), (WIDTH - 35, 35, -1, 1), (35, HEIGHT - 35, 1, -1), (WIDTH - 35, HEIGHT - 35, -1, -1)):
            draw.line((x, y, x + 130 * dx, y), fill=accent, width=7)
            draw.line((x, y, x, y + 130 * dy), fill=accent, width=7)


def draw_seal(image, template, rng):
    """Кругла печатка з текстом по колу, трохи прозора."""
    size, color = 190, (35, 60, 150) if rng.random() < 0.8 else (110, 50, 130)
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.ellipse((3, 3, size - 4, size - 4), outline=color + (200,), width=4)
    draw.ellipse((38, 38, size - 39, size - 39), outline=color + (180,), width=2)
    label, face = template.institution.upper()[:34], font("LiberationSans-Bold", 13)
    for i, char in enumerate(label):
        angle = 360 * i / len(label)
        glyph = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        ImageDraw.Draw(glyph).text((size / 2, 12), char, font=face, fill=color + (210,), anchor="mt")
        layer.alpha_composite(glyph.rotate(-angle, center=(size / 2, size / 2), resample=Image.BICUBIC))
    code = str(rng.integers(10_000_000, 99_999_999))
    draw.text((size / 2, size / 2), code, font=font("LiberationSans-Bold", 15), fill=color + (210,), anchor="mm")
    layer = layer.rotate(float(rng.uniform(-25, 25)), resample=Image.BICUBIC)
    cx, cy = (int(c + rng.integers(-12, 13)) for c in template.seal)
    corner = (cx - size // 2, cy - size // 2)
    image.paste(layer, corner, layer)
    return corner[0], corner[1], corner[0] + size, corner[1] + size


def draw_signature(draw, template, rng):
    x0, y0 = (int(c + rng.integers(-8, 9)) for c in template.sign)
    points, phase = [], rng.uniform(0, 6.28, 4)
    for i in range(140):
        t = i / 139
        x = x0 + 170 * t + 14 * math.sin(9 * t + phase[0]) + 7 * math.sin(23 * t + phase[1])
        y = y0 + 32 + 24 * (1 - 0.6 * t) * math.sin(17 * t + phase[2]) + 8 * math.sin(41 * t + phase[3])
        points.append((x, y))
    draw.line(points, fill=(25, 35, 110), width=3, joint="curve")
    return x0 - 24, y0 - 6, x0 + 196, y0 + 72


def render(template: Template, rng) -> tuple:
    image = Image.new("RGB", (WIDTH, HEIGHT), template.paper)
    draw = ImageDraw.Draw(image)
    draw_border(draw, template)
    last = LAST[rng.integers(len(LAST))]
    first, middle = FIRST[rng.integers(len(FIRST))]
    ink, accent, regular, bold = template.ink, template.accent, template.font, template.bold
    put = lambda value, name, size, y, color=ink: put_text(draw, value, name, size, y, template, color)
    put(template.institution, bold, 30, 85, accent)
    put(template.title, bold, 54 if len(template.title) < 12 else 42, 150, accent)
    fields = {"number": put(f"№ {rng.integers(100, 999)}-{rng.integers(10_000, 99_999)}", regular, 24, 232)}
    put("цим підтверджується, що", regular, 24, 295)
    fields["name"] = put(f"{last} {first} {middle}", bold, 40, 335)
    put("успішно завершив(-ла) навчальну програму", regular, 24, 405)
    fields["program"] = put(f"«{PROGRAMS[rng.integers(len(PROGRAMS))]}»", bold, 32, 445)
    fields["hours"] = put(f"Обсяг: {rng.integers(3, 25) * 10} годин", regular, 26, 515)
    fields["grade"] = put(f"Підсумкова оцінка: {rng.integers(60, 100)} балів зі 100", regular, 28, 555)
    fields["date"] = put(f"{rng.integers(1, 29)} {MONTHS[rng.integers(12)]} {rng.integers(2019, 2027)} року", regular, 26, 605)
    boxes = {"signature": draw_signature(draw, template, rng)}
    boxes["seal"] = draw_seal(image, template, rng)
    return np.asarray(image), fields, boxes


def jpeg(image: np.ndarray, quality: int) -> np.ndarray:
    """Стискає у JPEG і розпаковує назад."""
    _, data = cv2.imencode(".jpg", cv2.cvtColor(image, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality])
    return cv2.cvtColor(cv2.imdecode(data, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)


def scan(template: Template, rng) -> Scan:
    """Друк і сканування: поворот, розмиття, нерівне освітлення, шум, перше стиснення."""
    clean, fields, boxes = render(template, rng)
    angle = float(rng.uniform(-0.8, 0.8))
    matrix = cv2.getRotationMatrix2D((WIDTH / 2, HEIGHT / 2), angle, 1)
    image = cv2.warpAffine(clean, matrix, (WIDTH, HEIGHT), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    image = cv2.GaussianBlur(image, (0, 0), float(rng.uniform(0.4, 0.9))).astype(np.float32)
    ramp = np.linspace(-1, 1, WIDTH, dtype=np.float32)[None, :, None] * rng.uniform(-5, 5)
    image = image * rng.uniform(0.93, 1.0) + ramp + rng.normal(0, rng.uniform(1, 4), image.shape).astype(np.float32)
    quality = int(rng.integers(70, 96))
    return Scan(jpeg(np.clip(image, 0, 255).astype(np.uint8), quality), template, fields, boxes, matrix, angle, quality)


def on_scan(shot: Scan, box, pad=3) -> tuple:
    """Прямокутник бланка в координатах скана, з урахуванням повороту."""
    x0, y0, x1, y1 = box
    corners = np.array([[x0, y0, 1], [x1, y0, 1], [x0, y1, 1], [x1, y1, 1]], dtype=np.float32) @ shot.matrix.T
    left, top = np.floor(corners.min(0)).astype(int) - pad
    right, bottom = np.ceil(corners.max(0)).astype(int) + pad
    return max(0, left), max(0, top), min(WIDTH, right), min(HEIGHT, bottom)


def wipe(image, box, rng):
    """Стирає вміст: фон сусідніх пікселів плюс легкий шум."""
    x0, y0, x1, y1 = box
    area = image[y0:y1, x0:x1]
    ring = np.concatenate([image[max(0, y0 - 4):y0, x0:x1].reshape(-1, 3), image[y1:y1 + 4, x0:x1].reshape(-1, 3)])
    noise = rng.normal(0, rng.uniform(0.3, 2.5), area.shape)
    image[y0:y1, x0:x1] = np.clip(np.median(ring, axis=0) + noise, 0, 255).astype(np.uint8)


def write(image, shot: Scan, text: Text, value: str, start: int, rng):
    """Друкує новий текст на місці старого. Уважний підроблювач повторює шрифт, кут і розмиття."""
    careful = rng.random() < 0.6
    name = text.font if careful else ["LiberationSans-Regular", "DejaVuSans", "LiberationSerif-Regular"][rng.integers(3)]
    layer = Image.new("L", (WIDTH, HEIGHT), 0)
    x, y = text.chars[start][:2]
    ImageDraw.Draw(layer).text((x, y), value, font=font(name, text.size), fill=255)
    alpha = cv2.warpAffine(np.asarray(layer), shot.matrix, (WIDTH, HEIGHT), flags=cv2.INTER_CUBIC)
    alpha = cv2.GaussianBlur(alpha, (0, 0), float(rng.uniform(0.4, 0.9)) if careful else 0.35)[..., None] / 255
    image[:] = np.clip(image * (1 - alpha) + np.array(shot.template.ink) * alpha, 0, 255).astype(np.uint8)


def replace(image, shot, text, start, end, value, rng):
    """Замінює символи [start, end) рядка text на value. Повертає змінену область."""
    chars = text.chars[start:end]
    box = (chars[0][0], chars[0][1], chars[-1][2], chars[0][3])
    area = on_scan(shot, box)
    wipe(image, area, rng)
    write(image, shot, text, value, start, rng)
    width = font(text.font, text.size).getlength(value) * 1.25  # запас на ширший чужий шрифт
    return on_scan(shot, (box[0], box[1], max(box[2], box[0] + width), box[3]))


def splice(image, shot, donor: Scan, kind):
    """Переносить печатку або підпис із чужого документа. Темніший піксель перемагає."""
    x0, y0, x1, y1 = on_scan(donor, donor.boxes[kind], 0)
    patch = donor.image[y0:y1, x0:x1]
    tx0, ty0, _, _ = on_scan(shot, shot.boxes[kind], 0)
    height, width = min(y1 - y0, HEIGHT - ty0), min(x1 - x0, WIDTH - tx0)
    target = image[ty0:ty0 + height, tx0:tx0 + width]
    background = np.median(target.reshape(-1, 3), axis=0)
    shift = background - np.median(patch.reshape(-1, 3), axis=0)
    target[:] = np.clip(patch[:height, :width] + shift, 0, 255).astype(np.uint8)
    return tx0, ty0, tx0 + width, ty0 + height


def forge(shot: Scan, kind: str, rng) -> tuple:
    """Повертає підроблений скан і маску змінених пікселів."""
    image, fields = shot.image.copy(), shot.fields
    if kind == "grade_replace":
        text = fields["grade"]
        start = text.value.index(":") + 2
        old = int(text.value[start:start + 2])
        area = replace(image, shot, text, start, start + 2, str(rng.integers(max(90, old + 1), 101) if old < 99 else 100)[:2], rng)
    elif kind == "name_replace":
        text = fields["name"]
        end = text.value.index(" ")
        options = [n for n in LAST if n != text.value[:end] and abs(len(n) - end) <= 1]
        area = replace(image, shot, text, 0, end, options[rng.integers(len(options))], rng)
    elif kind == "date_replace":
        text = fields["date"]
        start = text.value.index(" року") - 4
        years = [y for y in range(2019, 2027) if str(y) != text.value[start:start + 4]]
        area = replace(image, shot, text, start, start + 4, str(years[rng.integers(len(years))]), rng)
    elif kind == "digit_copy_move":
        # Копіює цифру з номера, обсягу чи дати на місце першої цифри оцінки, якщо можна – більшу
        grade = fields["grade"]
        position = grade.value.index(":") + 2
        digits = [(ch, box) for name in ("number", "hours", "date") for ch, box in zip(fields[name].value, fields[name].chars)
                  if ch.isdigit() and ch != grade.value[position]]
        source = [box for ch, box in digits if ch > grade.value[position]] or [box for _, box in digits]
        sx0, sy0, sx1, sy1 = on_scan(shot, source[rng.integers(len(source))], 1)
        tx0, ty0, _, _ = on_scan(shot, grade.chars[position], 1)
        height, width = sy1 - sy0, sx1 - sx0
        image[ty0:ty0 + height, tx0:tx0 + width] = shot.image[sy0:sy1, sx0:sx1]
        area = (tx0, ty0, tx0 + width, ty0 + height)
    elif kind in ("seal_splice", "signature_splice"):
        donor = scan(shot.template, rng)
        area = splice(image, shot, donor, kind.split("_")[0])
    else:
        area = on_scan(shot, fields["hours"].box)
        wipe(image, area, rng)
    mask = np.zeros((HEIGHT, WIDTH), np.uint8)
    mask[area[1]:area[3], area[0]:area[2]] = 255
    return image, mask


def make_certificate(args) -> list:
    """Один сертифікат: оригінал і, з імовірністю forged_share, його підробка."""
    index, seed, out, forged_share = args
    rng = np.random.default_rng([seed, index])
    template_id = int(rng.integers(len(TEMPLATES)))
    shot = scan(TEMPLATES[template_id], rng)
    rows = []

    def save(image, mask, label, kind):
        name = f"{index:05d}_{kind}"
        quality = int(rng.integers(70, 96))
        path = out / "images" / f"{name}.jpg"
        cv2.imwrite(str(path), cv2.cvtColor(image, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality])
        if label:
            cv2.imwrite(str(out / "masks" / f"{name}.png"), mask)
        rows.append({"file": f"{name}.jpg", "certificate_id": index, "template": template_id, "label": label, "type": kind,
                     "tampered_share": round(float((mask > 0).mean()), 6), "scan_quality": shot.quality,
                     "saved_quality": quality, "angle": round(shot.angle, 3), "file_size": path.stat().st_size})

    save(shot.image, np.zeros((HEIGHT, WIDTH), np.uint8), 0, "original")
    if rng.random() < forged_share:
        kind = FORGERY_TYPES[rng.integers(len(FORGERY_TYPES))]
        save(*forge(shot, kind, rng), 1, kind)
    return rows


def generate(out: Path, count: int, seed: int = 42, forged_share: float = 0.5, workers: int = 2) -> Path:
    for folder in ("images", "masks"):
        (out / folder).mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(workers) as pool:
        tasks = ((i, seed, out, forged_share) for i in range(count))
        rows = [row for result in pool.map(make_certificate, tasks, chunksize=20) for row in result]
    with open(out / "dataset.csv", "w", newline="", encoding="utf8") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    return out / "dataset.csv"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=int, default=3000, help="кількість сертифікатів")
    parser.add_argument("--out", type=Path, default=Path("ml/data"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, default=2)
    options = parser.parse_args()
    print(generate(options.out, options.count, options.seed, workers=options.workers))
