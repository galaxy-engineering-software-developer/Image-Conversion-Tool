"""画像変換コア: PNG / JPEG / GIF / WebP / BMP の相互変換 (Pillow)"""
from __future__ import annotations

import os
from PIL import Image, ImageSequence

FORMATS = {
    "PNG":  {"ext": ".png",  "pil": "PNG"},
    "JPEG": {"ext": ".jpg",  "pil": "JPEG"},
    "GIF":  {"ext": ".gif",  "pil": "GIF"},
    "WebP": {"ext": ".webp", "pil": "WEBP"},
    "BMP":  {"ext": ".bmp",  "pil": "BMP"},
}
ANIMATED_OUT = {"GIF", "WebP"}


def _flatten(img: Image.Image, bg=(255, 255, 255)) -> Image.Image:
    """透過を背景色で合成して RGB にする (JPEG/BMP 用)"""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        base = Image.new("RGBA", rgba.size, bg + (255,))
        return Image.alpha_composite(base, rgba).convert("RGB")
    return img.convert("RGB")


def _prepare_frame(img: Image.Image, fmt: str, bg=(255, 255, 255)) -> Image.Image:
    if fmt in ("JPEG", "BMP"):
        return _flatten(img, bg)
    if fmt == "GIF":
        if img.mode in ("RGBA", "LA"):
            return img.convert("RGBA")
        return img.convert("RGBA") if img.mode == "P" and "transparency" in img.info else img.convert("RGB")
    # PNG / WebP は透過保持
    if img.mode == "P":
        return img.convert("RGBA") if "transparency" in img.info else img.convert("RGB")
    if img.mode in ("CMYK",):
        return img.convert("RGB")
    return img


def convert_image(src: str, dst_dir: str, fmt: str, quality: int = 90,
                  bg=(255, 255, 255)) -> str:
    """1ファイルを変換して出力パスを返す"""
    fmt = fmt.upper()
    if fmt == "JPG":
        fmt = "JPEG"
    # FORMATS のキー表記 (WebP など) に正規化
    canonical = {k.upper(): k for k in FORMATS}
    if fmt not in canonical:
        raise ValueError(f"未対応の形式: {fmt}")
    fmt = canonical[fmt]
    info = FORMATS[fmt]
    base = os.path.splitext(os.path.basename(src))[0]
    dst = os.path.join(dst_dir, base + info["ext"])
    # 同名回避
    n = 1
    while os.path.exists(dst) and os.path.abspath(dst) != os.path.abspath(src):
        dst = os.path.join(dst_dir, f"{base}_{n}{info['ext']}")
        n += 1

    os.makedirs(dst_dir, exist_ok=True)
    with Image.open(src) as im:
        frames = []
        durations = []
        is_animated = getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1
        if is_animated:
            for frame in ImageSequence.Iterator(im):
                frames.append(_prepare_frame(frame.copy(), fmt, bg))
                durations.append(frame.info.get("duration", im.info.get("duration", 100)))
        else:
            frames.append(_prepare_frame(im.copy(), fmt, bg))

        save_kwargs = {}
        if fmt in ("JPEG", "WebP"):
            save_kwargs["quality"] = int(quality)
        if fmt == "WebP":
            save_kwargs["method"] = 4

        if fmt in ANIMATED_OUT and len(frames) > 1:
            save_kwargs.update(save_all=True, append_images=frames[1:],
                               duration=durations, loop=im.info.get("loop", 0))
            frames[0].save(dst, info["pil"], **save_kwargs)
        elif fmt == "GIF" and len(frames) > 1:
            frames[0].save(dst, info["pil"], save_all=True,
                           append_images=frames[1:], duration=durations,
                           loop=im.info.get("loop", 0))
        else:
            frames[0].save(dst, info["pil"], **save_kwargs)
    return dst
