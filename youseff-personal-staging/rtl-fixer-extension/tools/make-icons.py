"""Draws the extension icons (icons/icon{16,32,48,128}.png). Run: npm run icons"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
OUT = Path(__file__).resolve().parent.parent / "icons"
BLUE = (31, 111, 235, 255)
WHITE = (255, 255, 255, 255)


def draw(size: int) -> Image.Image:
    scale = 8  # draw big, shrink for smooth edges
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s * 0.22, fill=BLUE)
    # Arabic letter ain over a right-pointing arrow: "Arabic, the right way round".
    font = ImageFont.truetype(FONT, int(s * 0.58))
    d.text((s * 0.5, s * 0.42), "ع", font=font, fill=WHITE, anchor="mm")
    y = s * 0.80
    w = max(scale * 2, s * 0.07)
    d.line([(s * 0.22, y), (s * 0.74, y)], fill=WHITE, width=int(w))
    d.polygon([(s * 0.80, y), (s * 0.66, y - s * 0.09), (s * 0.66, y + s * 0.09)], fill=WHITE)
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for size in (16, 32, 48, 128):
        draw(size).save(OUT / f"icon{size}.png")
        print("wrote", OUT / f"icon{size}.png")
