"""Encode responsive public assets from the original photographs using Pillow."""
import argparse
from pathlib import Path

from PIL import Image, ImageOps


SOURCE = Path(__file__).resolve().parents[1] / "static" / "images"
SIZES = {
    "hero_bg_1": (640, 1080, 1800),
    "hero_bg_4": (640, 1080, 1800),
    "construction-supply": (420, 800),
    "electrical-plumbing": (420, 800),
    "printing-branding": (420, 800),
    "img_1": (420, 700),
    "img_4": (420, 700),
    "industries-crane": (640, 1080, 1600, 2200),
    "how-it-works-port": (640, 1080, 1600, 2200),
    "about-hero": (640, 1080, 1600, 2200),
}

GALLERY = ("education", "office", "linen", "medical")
BANNERS = ("road", "forklift", "warehouse", "air", "dispatch")
SOURCE_FILES = {
    "industries-crane": "lucas-van-oort-fBZOVyF-96w-unsplash.jpg",
    "how-it-works-port": "barrett-ward-5WQJ_ejZ7y8-unsplash.jpg",
    "about-hero": "elevate-dI-aXC7DWpQ-unsplash.jpg",
}


def build(source=SOURCE, sizes=SIZES):
    output = SOURCE / "web"
    output.mkdir(exist_ok=True)
    for name, widths in sizes.items():
        source_file = SOURCE_FILES.get(name, f"{name}.jpg")
        with Image.open(source / source_file) as original:
            photo = ImageOps.exif_transpose(original).convert("RGB")
            for width in widths:
                if width > photo.width:
                    raise ValueError(f"{name} is only {photo.width}px wide")
                if name in GALLERY:
                    height = round(width * 2 / 3)
                elif name in BANNERS:
                    height = round(width * (0.60 if width == 640 else 0.34))
                else:
                    height = round(photo.height * width / photo.width)
                path = output / f"{name}-{width}.webp"
                frame = ImageOps.fit(photo, (width, height), Image.Resampling.LANCZOS,
                                     centering=(0.5, 0.65 if name == "road" else 0.5))
                frame.save(path, quality=67 if name == "port" else 78, method=6)
                print(path.name, height, path.stat().st_size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--unsplash", type=Path, help="Folder of source JPEGs listed in PHOTO_CREDITS.md")
    args = parser.parse_args()
    if args.unsplash:
        build(args.unsplash, {
            "port": (640, 1080, 1600),
            **{name: (420, 800) for name in GALLERY},
            **{name: (640, 1080, 1600) for name in BANNERS},
            "industries-crane": SIZES["industries-crane"],
            "how-it-works-port": SIZES["how-it-works-port"],
            "about-hero": SIZES["about-hero"],
        })
    else:
        build()
