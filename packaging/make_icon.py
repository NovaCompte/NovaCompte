"""Draw the NovaCompte brand mark: launcher/assets/newmoney.ico (16, 32, 48 and 256 px) and packaging/mac/NovaCompte.icns (32 to 1024 px).

The mark is the one of frontend/assets/favicon.svg: a rounded square in the accent colour with
a white "N" stroke, on a 24 x 24 grid. Each size is drawn 8 times larger and scaled down, for
smooth edges. Run it again after a change of the mark, then commit both files:

    python packaging/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ICON_PATH = ROOT / "launcher" / "assets" / "newmoney.ico"
SIZES = (16, 32, 48, 256)
MAC_ICON_PATH = ROOT / "packaging" / "mac" / "NovaCompte.icns"
MAC_SIZES = (32, 64, 128, 256, 512, 1024)
MAC_MARK = 824 / 1024
"""Share of the square a Mac icon fills: the rest is the transparent margin of every icon of the Dock."""
SUPERSAMPLING = 8
GRID = 24.0
ACCENT = "#4753d9"
CORNER_RADIUS = 6.0
STROKE_WIDTH = 2.2
N_PATH = ((7.5, 16.5), (7.5, 7.5), (16.5, 16.5), (16.5, 7.5))
"""The favicon's path M7.5 16.5 v-9 l9 9 v-9, in grid units."""


def draw_mark(size: int) -> Image.Image:
    """Return the mark as a size x size RGBA image."""
    large = size * SUPERSAMPLING
    scale = large / GRID
    image = Image.new("RGBA", (large, large), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, large - 1, large - 1), radius=round(CORNER_RADIUS * scale), fill=ACCENT)
    points = [(x * scale, y * scale) for x, y in N_PATH]
    width = round(STROKE_WIDTH * scale)
    draw.line(points, fill="white", width=width, joint="curve")
    half = width / 2
    for x, y in (points[0], points[-1]):  # round line caps
        draw.ellipse((x - half, y - half, x + half, y + half), fill="white")
    return image.resize((size, size), Image.Resampling.LANCZOS)


def draw_mac_icon(size: int) -> Image.Image:
    """Return the mark with the margin of a Mac icon, as a size x size RGBA image."""
    mark = draw_mark(round(size * MAC_MARK))
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    offset = (size - mark.width) // 2
    image.paste(mark, (offset, offset))
    return image


def main() -> None:
    """Write both icons, with one frame drawn for each size."""
    frames = [draw_mark(size) for size in SIZES]
    ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
    frames[-1].save(ICON_PATH, format="ICO", sizes=[(size, size) for size in SIZES], append_images=frames[:-1])
    mac_frames = [draw_mac_icon(size) for size in MAC_SIZES]
    mac_frames[-1].save(MAC_ICON_PATH, format="ICNS", append_images=mac_frames[:-1])
    print(f"Icônes écrites : {ICON_PATH}, {MAC_ICON_PATH}")


if __name__ == "__main__":
    main()
