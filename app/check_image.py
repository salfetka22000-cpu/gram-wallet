
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import db


STATIC_DIR = Path(__file__).resolve().parent / "static"


def _font(size: int, bold: bool = False):
    candidates = [
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]

    for candidate in candidates:
        if Path(candidate).is_file():
            return ImageFont.truetype(candidate, size=size)

    try:
        return ImageFont.truetype(
            "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
            size=size,
        )
    except OSError:
        return ImageFont.load_default(size=size)


async def render_check_image(check_id: str) -> bytes:
    """Render the image that is attached directly to a Telegram check message."""

    row = await db.get_check(check_id)

    if not row:
        raise ValueError("Check not found")

    template = STATIC_DIR / "check_template.png"

    if not template.is_file():
        raise RuntimeError("Check image template is missing")

    image = Image.open(template).convert("RGB")
    draw = ImageDraw.Draw(image)

    width, height = image.size

    code = " ".join(
        check_id[index:index + 4].upper()
        for index in range(0, len(check_id), 4)
    )

    amount_number = str(row["amount"])
    amount_unit = " Grams"

    user = await db.get_user(row["creator_id"])
    name = (user["display_name"] or "GRAM User")[:28]

    code_font = _font(max(18, int(width * 0.015)), True)
    amount_font = _font(max(96, int(width * 0.075)), True)
    name_font = _font(max(30, int(width * 0.024)), True)

    # Код чека — немного жирнее
    draw.text(
        (int(width * 0.035), int(height * 0.045)),
        code,
        font=code_font,
        fill=(185, 218, 255),
        stroke_width=1,
        stroke_fill=(185, 218, 255),
    )

    # Рассчитываем ширину суммы
    amount_number_box = draw.textbbox(
        (0, 0),
        amount_number,
        font=amount_font,
    )

    amount_unit_box = draw.textbbox(
        (0, 0),
        amount_unit,
        font=amount_font,
    )

    amount_number_width = amount_number_box[2] - amount_number_box[0]
    amount_unit_width = amount_unit_box[2] - amount_unit_box[0]

    amount_x = (
        width - amount_number_width - amount_unit_width
    ) / 2

    amount_y = int(height * 0.60)

    # Основная сумма — максимально жирная
    draw.text(
        (amount_x, amount_y),
        amount_number,
        font=amount_font,
        fill=(255, 255, 255),
        stroke_width=3,
        stroke_fill=(255, 255, 255),
    )

    # GRAMS — тоже жирнее, сохраняем голубой цвет
    draw.text(
        (amount_x + amount_number_width, amount_y),
        amount_unit,
        font=amount_font,
        fill=(73, 177, 246),
        stroke_width=3,
        stroke_fill=(73, 177, 246),
    )

    # Имя пользователя
    draw.text(
        (int(width * 0.04), int(height * 0.925)),
        name,
        font=name_font,
        fill=(245, 250, 255),
        stroke_width=2,
        stroke_fill=(245, 250, 255),
    )

    output = BytesIO()
    image.save(output, format="PNG", optimize=True)

    return output.getvalue()
