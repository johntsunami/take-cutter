"""Draw the Take Cutter icon (white scissors on a green rounded square).

Writes takecutter/assets/icon.ico (all Windows sizes) and icon.png.
"""
from pathlib import Path

from PIL import Image, ImageDraw

GREEN = (47, 111, 94, 255)
WHITE = (255, 255, 255, 255)
S = 1024  # draw big, then shrink for smooth edges


def blade(d, a, b, wa, wb):
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    n = (dx * dx + dy * dy) ** 0.5
    px, py = -dy / n, dx / n
    d.polygon([(ax + px * wa, ay + py * wa), (bx + px * wb, by + py * wb),
               (bx - px * wb, by - py * wb), (ax - px * wa, ay - py * wa)], fill=WHITE)


def draw(bold: bool = False) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([24, 24, S - 24, S - 24], radius=220, fill=GREEN)
    left, right = (360, 760), (664, 760)
    wa, wb, ro, ri = (72, 30, 150, 70) if bold else (46, 12, 128, 74)  # thicker lines for tiny sizes
    blade(d, left, (712, 170), wa, wb)   # each blade runs from one handle to the far tip
    blade(d, right, (312, 170), wa, wb)
    for cx, cy in (left, right):          # the finger rings
        d.ellipse([cx - ro, cy - ro, cx + ro, cy + ro], fill=WHITE)
        d.ellipse([cx - ri, cy - ri, cx + ri, cy + ri], fill=GREEN)
    d.ellipse([512 - 30, 501 - 30, 512 + 30, 501 + 30], fill=GREEN)  # the pivot screw
    d.ellipse([512 - 14, 501 - 14, 512 + 14, 501 + 14], fill=WHITE)
    return img


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "takecutter" / "assets"
    out.mkdir(exist_ok=True)
    normal, bold = draw(), draw(bold=True)
    normal.resize((256, 256), Image.LANCZOS).save(out / "icon.png")
    bold.resize((64, 64), Image.LANCZOS).save(out / "tray.png")  # the little icon by the clock
    small = [bold.resize((n, n), Image.LANCZOS) for n in (16, 20, 24, 32)]
    large = [normal.resize((n, n), Image.LANCZOS) for n in (48, 64, 128, 256)]
    large[-1].save(out / "icon.ico", format="ICO", append_images=small + large[:-1],
                   sizes=[(n, n) for n in (16, 20, 24, 32, 48, 64, 128, 256)])
    print("wrote", out / "icon.ico")
