"""Builds the app icon set from the KODEX portrait. Developer tool: needs Pillow. The outputs are committed in assets/.

    python3 tools/make_icons.py ../kodex8.png
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
APP_ID = 'dev.kodex.ide'
CROP = (150, 0, 730, 580)
RADIUS = 0.22


def rounded(image: Image.Image, size: int) -> Image.Image:
    scale = 4  
    mask = Image.new('L', (size * scale, size * scale), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size * scale - 1, size * scale - 1), radius=int(size * scale * RADIUS), fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)
    out = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    out.paste(image.resize((size, size), Image.LANCZOS).convert('RGBA'), (0, 0), mask)
    return out


def main() -> int:
    source = Path(sys.argv[1] if len(sys.argv) > 1 else '../kodex8.png')
    root = Path(__file__).resolve().parent.parent / 'assets' / 'icons' / 'hicolor'
    portrait = Image.open(source).convert('RGBA')
    # Flatten onto black first: the portrait has a black background and any transparent edge should not show through.
    base = Image.new('RGBA', portrait.size, (0, 0, 0, 255))
    base.alpha_composite(portrait)
    square = base.crop(CROP)
    for size in SIZES:
        target = root / f'{size}x{size}' / 'apps'
        target.mkdir(parents=True, exist_ok=True)
        rounded(square, size).save(target / f'{APP_ID}.png', optimize=True)
    rounded(square, 512).save(root.parent / f'{APP_ID}-preview.png', optimize=True)
    print(f'wrote {len(SIZES)} sizes under {root}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
