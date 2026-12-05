"""Draws the PhonePad app icon (same design as static/icon.svg) at every size Windows needs."""
import os
from PIL import Image, ImageDraw

NAVY, GOLD, CHALK = (24, 33, 74, 255), (242, 194, 48, 255), (238, 240, 232, 255)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "desktop", "assets")

def draw(size=1024):
    k = size / 512
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=112 * k, fill=NAVY)
    def circle(cx, cy, r, **kw):
        d.ellipse([(cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k], **kw)
    circle(170, 270, 86, outline=GOLD, width=int(22 * k))
    circle(170, 270, 34, fill=GOLD)
    for cx, cy, col in [(350, 200, CHALK), (350, 340, CHALK), (280, 270, CHALK), (420, 270, GOLD)]:
        circle(cx, cy, 34, fill=col)
    return im

big = draw()
os.makedirs(OUT, exist_ok=True)
big.save(os.path.join(OUT, "icon.ico"), sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
big.resize((64, 64), Image.LANCZOS).save(os.path.join(OUT, "tray.png"))
big.resize((512, 512), Image.LANCZOS).save(os.path.join(OUT, "icon-512.png"))
print("icons written to", os.path.abspath(OUT))
