"""Crop the 8 rounded-square app icons out of the two 2x2 concept sheets.

Usage:  .venv\\Scripts\\python.exe tools\\crop_icons.py
Input:  assets/raw_icons/sheet1.(webp|jpg|png), sheet2.(...)
Output: assets/icons/<name>.png (256x256, transparent corners) and <name>.ico
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "assets" / "raw_icons"
OUT_DIR = ROOT / "assets" / "icons"

SHEETS = {
    "sheet1": ["01_pulse", "02_radar", "03_hud", "04_telemetry"],
    "sheet2": ["a_liquid_glass", "b_dark_titanium", "c_sapphire_lens", "d_frosted_ceramic"],
}
ICO_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
OUTPUT_SIZE = 256
CORNER_RATIO = 0.225  # squircle-ish corner radius relative to icon side
INSET_RATIO = 0.012   # trim the soft anti-aliased/glow rim


def find_sheet(stem: str) -> Path:
    for ext in (".webp", ".jpg", ".jpeg", ".png"):
        path = RAW_DIR / f"{stem}{ext}"
        if path.exists():
            return path
    raise FileNotFoundError(f"missing {stem}.webp/.jpg/.png in {RAW_DIR}")


def icon_mask(sheet: Image.Image, step: int) -> Image.Image:
    """Binary mask of 'not background' pixels on a downscaled sheet.

    The sheet background is a dark, desaturated gradient; icon tiles are
    either saturated (purple/blue glass) or clearly brighter (titanium,
    ceramic).  Thin text strokes and divider lines are removed by opening.
    """
    small = sheet.convert("RGB").resize((sheet.width // step, sheet.height // step), Image.BOX)
    hsv = small.convert("HSV")
    _, sat, val = hsv.split()
    lum = small.convert("L")
    sat_mask = ImageChops.multiply(sat.point(lambda v: 255 if v > 110 else 0),
                                   val.point(lambda v: 255 if v > 90 else 0))
    lum_mask = lum.point(lambda v: 255 if v > 88 else 0)
    mask = ImageChops.lighter(sat_mask, lum_mask)
    mask = mask.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))  # close holes
    return mask.filter(ImageFilter.MinFilter(7)).filter(ImageFilter.MaxFilter(7))  # drop text/lines


def blobs(mask: Image.Image) -> list[tuple[int, int, int, int, int]]:
    """Connected components as (area, x0, y0, x1, y1), largest first."""
    w, h = mask.size
    px = mask.load()
    seen = bytearray(w * h)
    found = []
    for sy in range(h):
        for sx in range(w):
            if seen[sy * w + sx] or not px[sx, sy]:
                continue
            stack = [(sx, sy)]
            seen[sy * w + sx] = 1
            area, x0, y0, x1, y1 = 0, sx, sy, sx, sy
            while stack:
                x, y = stack.pop()
                area += 1
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= nx < w and 0 <= ny < h and not seen[ny * w + nx] and px[nx, ny]:
                        seen[ny * w + nx] = 1
                        stack.append((nx, ny))
            found.append((area, x0, y0, x1 + 1, y1 + 1))
    return sorted(found, reverse=True)


def locate_icons(sheet: Image.Image, count: int = 4, step: int = 4) -> list[tuple[int, int, int, int]]:
    """Square boxes of the `count` icon tiles, ordered row by row (TL, TR, BL, BR)."""
    candidates = []
    for area, x0, y0, x1, y1 in blobs(icon_mask(sheet, step)):
        bw, bh = x1 - x0, y1 - y0
        if bw < 20 or bh < 20 or not 0.75 < bw / bh < 1.33:
            continue  # text runs and lines are far from square
        if area < 0.3 * bw * bh:
            continue
        candidates.append((x0, y0, x1, y1))
        if len(candidates) == count:
            break
    if len(candidates) < count:
        raise ValueError(f"found {len(candidates)} icon tiles, expected {count}")
    # Every tile on a sheet has the same size; the median side ignores the
    # glow of glassy tiles and the dark rim of the titanium tile.
    sides = sorted(max(x1 - x0, y1 - y0) for x0, y0, x1, y1 in candidates)
    side = sides[len(sides) // 2] * step
    boxes = []
    for x0, y0, x1, y1 in candidates:
        cx, cy = (x0 + x1) / 2 * step, (y0 + y1) / 2 * step
        boxes.append((round(cx - side / 2), round(cy - side / 2), round(cx + side / 2), round(cy + side / 2)))
    mid_y = sum(b[1] + b[3] for b in boxes) / (2 * len(boxes))
    return sorted(boxes, key=lambda b: (b[1] > mid_y, b[0]))


def rounded_mask(size: int, radius: float, scale: int = 4) -> Image.Image:
    big = Image.new("L", (size * scale, size * scale), 0)
    ImageDraw.Draw(big).rounded_rectangle(
        (0, 0, size * scale - 1, size * scale - 1), radius=radius * scale, fill=255
    )
    return big.resize((size, size), Image.LANCZOS)


def crop_icon(sheet: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    x0, y0, x1, y1 = box
    inset = round((x1 - x0) * INSET_RATIO)
    tile = sheet.crop((x0 + inset, y0 + inset, x1 - inset, y1 - inset))
    tile = tile.convert("RGBA").resize((OUTPUT_SIZE, OUTPUT_SIZE), Image.LANCZOS)
    tile.putalpha(rounded_mask(OUTPUT_SIZE, OUTPUT_SIZE * CORNER_RATIO))
    return tile


def crop_all(out_dir: Path = OUT_DIR) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for stem, names in SHEETS.items():
        sheet = Image.open(find_sheet(stem)).convert("RGB")
        for name, box in zip(names, locate_icons(sheet, len(names))):
            icon = crop_icon(sheet, box)
            png = out_dir / f"{name}.png"
            icon.save(png)
            icon.save(out_dir / f"{name}.ico", sizes=ICO_SIZES)
            written.append(png)
    return written


if __name__ == "__main__":
    for path in crop_all():
        print(path.relative_to(ROOT))
    sys.exit(0)
