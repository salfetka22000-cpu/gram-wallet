from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import db


STATIC_DIR = Path(__file__).resolve().parent / "static"


def _font(size: int, bold: bool = False):
    candidates = [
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
    return ImageFont.load_default()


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
    code = " ".join(check_id[index:index + 4].upper() for index in range(0, len(check_id), 4))
    amount = f"{row['amount']} Grams"
    user = await db.get_user(row["creator_id"])
    name = (user["display_name"] or "GRAM User")[:28]

    code_font = _font(max(18, int(width * 0.015)), True)
    amount_font = _font(max(48, int(width * 0.062)), True)
    name_font = _font(max(18, int(width * 0.020)), True)

    draw.text((int(width * 0.035), int(height * 0.045)), code, font=code_font, fill=(185, 218, 255))
    amount_box = draw.textbbox((0, 0), amount, font=amount_font)
    amount_width = amount_box[2] - amount_box[0]
    draw.text(((width - amount_width) / 2, int(height * 0.62)), amount, font=amount_font, fill=(255, 255, 255))
    draw.text((int(width * 0.04), int(height * 0.925)), name, font=name_font, fill=(245, 250, 255))

    output = BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()
