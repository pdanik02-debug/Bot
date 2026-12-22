"""Validation and normalization of private screenshot evidence."""
from io import BytesIO

from PIL import Image, UnidentifiedImageError

MAX_BYTES = 4 * 1024 * 1024
MAX_PIXELS = 10_000_000


def screenshot(data):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise ValueError("Нужен скриншот PNG или JPEG до 4 МБ.")
    try:
        with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as source:
            if source.width * source.height > MAX_PIXELS or getattr(source, "n_frames", 1) != 1:
                raise ValueError("Прикрепите один скриншот до 10 мегапикселей.")
            image = source.convert("RGB")
            pixels = Image.new("RGB", image.size)
            pixels.paste(image)
            buffer = BytesIO()
            pixels.save(buffer, format="PNG")
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Не удалось прочитать скриншот PNG или JPEG.") from exc
    if buffer.tell() > MAX_BYTES:
        raise ValueError("Скриншот превышает допустимый размер после обработки.")
    return buffer.getvalue()
