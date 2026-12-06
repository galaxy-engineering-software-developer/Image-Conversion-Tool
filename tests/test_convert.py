import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image
from convert_core import convert_image, FORMATS

tmp = os.path.join(os.path.dirname(__file__), "tmp")
os.makedirs(tmp, exist_ok=True)
src_dir = os.path.join(tmp, "src"); out_dir = os.path.join(tmp, "out")
os.makedirs(src_dir, exist_ok=True)

# テスト素材: 透過PNG / JPEG / アニメGIF / WebP
Image.new("RGBA", (64, 48), (255, 0, 0, 128)).save(f"{src_dir}/a.png")
Image.new("RGB", (64, 48), (0, 128, 255)).save(f"{src_dir}/b.jpg")
frames = [Image.new("RGB", (32, 32), c) for c in [(255,0,0),(0,255,0),(0,0,255)]]
frames[0].save(f"{src_dir}/c.gif", save_all=True, append_images=frames[1:], duration=100, loop=0)
Image.new("RGB", (64, 48), (10, 200, 100)).save(f"{src_dir}/d.webp")

fails = []
for src in ["a.png", "b.jpg", "c.gif", "d.webp"]:
    for fmt in FORMATS:
        try:
            dst = convert_image(f"{src_dir}/{src}", out_dir, fmt, 90)
            with Image.open(dst) as im:
                got = im.format
                expect = {"JPEG": "JPEG", "WebP": "WEBP"}.get(fmt, fmt)
                status = "OK" if got == expect else f"FORMAT MISMATCH got={got}"
                extra = ""
                if src == "c.gif" and fmt in ("GIF", "WebP"):
                    extra = f" frames={getattr(im, 'n_frames', 1)}"
                    if getattr(im, "n_frames", 1) != 3:
                        status = "ANIM LOST"
                print(f"{src} -> {fmt}: {status} size={im.size}{extra} file={os.path.basename(dst)}")
                if status != "OK":
                    fails.append((src, fmt, status))
        except Exception as e:
            print(f"{src} -> {fmt}: ERROR {e}")
            fails.append((src, fmt, str(e)))

print("\nRESULT:", "ALL OK" if not fails else f"FAILS={fails}")
sys.exit(1 if fails else 0)
