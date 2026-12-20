import argparse, os
from PIL import Image, ImageFilter

def make_tile(img, scale=6, blur=1.0):
    w, h = img.size
    sw, sh = max(1, w // scale), max(1, h // scale)
    small = img.resize((sw, sh), Image.Resampling.LANCZOS)
    if blur > 0:
        small = small.filter(ImageFilter.GaussianBlur(blur))
    return small.resize((w, h), Image.Resampling.BICUBIC)

def main():
    ap = argparse.ArgumentParser(description="Generate Tile controlnet hint from an image")
    ap.add_argument("input")
    ap.add_argument("--out", default=None)
    ap.add_argument("--scale", type=int, default=6)
    ap.add_argument("--blur", type=float, default=1.0)
    args = ap.parse_args()
    im = Image.open(args.input).convert("RGB")
    hint = make_tile(im, args.scale, args.blur)
    out = args.out or os.path.splitext(args.input)[0] + "_tile.png"
    hint.save(out)
    print(out)

if __name__ == "__main__":
    main()
