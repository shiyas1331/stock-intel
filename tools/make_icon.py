"""Generate the app icons. Needs Pillow: `pip install Pillow`.

    python -m tools.make_icon

Deliberately a script rather than a committed binary nobody can edit. The brand is two
values — the app's dark background and its "up" green — and both already live in
app/src/theme.ts, so the icon cannot drift from the UI it belongs to.

Android adaptive icons crop the foreground to a shape the launcher chooses, which can be a
circle. Everything that must survive sits inside the centre 66%; the rest is bleed.
"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "app" / "assets"

BG = (14, 17, 22)        # C.bg
GREEN = (63, 191, 134)   # C.up
DIM = (138, 149, 163)    # C.dim
SIZE = 1024

# A rising line with one dip, in the centre-safe area. Fractions of the canvas so the
# shape is identical at every size.
LINE = [(0.26, 0.64), (0.38, 0.52), (0.46, 0.58), (0.58, 0.40), (0.68, 0.46), (0.76, 0.32)]


def _draw_mark(img: Image.Image, colour, width_frac: float = 0.055) -> None:
    d = ImageDraw.Draw(img)
    w = int(SIZE * width_frac)
    points = [(x * SIZE, y * SIZE) for x, y in LINE]
    d.line(points, fill=colour, width=w, joint="curve")
    # Round the ends: PIL's line joints are mitred, and a blunt stop reads as clipped.
    r = w // 2
    for x, y in (points[0], points[-1]):
        d.ellipse([x - r, y - r, x + r, y + r], fill=colour)
    # A dot at the latest point, the way the price chart marks its newest bar.
    hx, hy = points[-1]
    hr = int(SIZE * 0.052)
    d.ellipse([hx - hr, hy - hr, hx + hr, hy + hr], fill=colour)
    d.ellipse([hx - hr // 2, hy - hr // 2, hx + hr // 2, hy + hr // 2], fill=BG)


def _baseline(img: Image.Image, colour) -> None:
    d = ImageDraw.Draw(img)
    y = 0.74 * SIZE
    d.line([(0.24 * SIZE, y), (0.78 * SIZE, y)], fill=colour, width=int(SIZE * 0.016))


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)

    full = Image.new("RGBA", (SIZE, SIZE), BG + (255,))
    _baseline(full, DIM)
    _draw_mark(full, GREEN)
    full.save(ASSETS / "icon.png")

    # Adaptive foreground is transparent; the launcher composites it over the background
    # layer and may crop it to any shape.
    fg = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    _baseline(fg, DIM)
    _draw_mark(fg, GREEN)
    fg.save(ASSETS / "android-icon-foreground.png")

    Image.new("RGBA", (SIZE, SIZE), BG + (255,)).save(ASSETS / "android-icon-background.png")

    # Themed icons are a single-colour silhouette; Android recolours it to match the
    # wallpaper, so anything drawn in a brand colour here would be discarded anyway.
    mono = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    _baseline(mono, (255, 255, 255))
    _draw_mark(mono, (255, 255, 255))
    mono.save(ASSETS / "android-icon-monochrome.png")

    full.resize((96, 96), Image.LANCZOS).save(ASSETS / "favicon.png")

    for name in ("icon.png", "android-icon-foreground.png", "android-icon-background.png",
                 "android-icon-monochrome.png", "favicon.png"):
        path = ASSETS / name
        print(f"  {name:<32s} {path.stat().st_size:>7d} bytes")


if __name__ == "__main__":
    main()
