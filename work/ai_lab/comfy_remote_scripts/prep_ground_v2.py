import numpy as np
from PIL import Image, ImageFilter

SRC = "/home/gyl/hrc_tools/ComfyUI/input/wuxia_target.png"
DST = "/home/gyl/hrc_tools/ComfyUI/input/wuxia_zoned.png"

im = Image.open(SRC).convert("RGB")
a = np.array(im).astype(np.int16)
r, g, b = a[:,:,0], a[:,:,1], a[:,:,2]

# orange dirt mask (excludes white/grey structure, blue/white character, green bush)
mask = (r > 105) & (r > g * 1.22) & (g > b * 1.05) & (b < 145) & (r - b > 55)

# IMPORTANT: protect character zone (center x 430..620, y 400..610) and roof zone
H, W = mask.shape
yy, xx = np.mgrid[0:H, 0:W]
protect = ((xx > 420) & (xx < 620) & (yy > 390) & (yy < 620))
mask[protect] = False

# also protect grey/white areas already excluded by color; erode slightly to avoid halo on pillars
mimg = Image.fromarray((mask * 255).astype(np.uint8))
mimg = mimg.filter(ImageFilter.MinFilter(5))
m = np.array(mimg).astype(np.float32) / 255.0
m = np.clip(m, 0, 1)[:,:,None]

# blurred ground removes worm pattern
blur = im.filter(ImageFilter.GaussianBlur(10))
ba = np.array(blur).astype(np.float32)
out = a.astype(np.float32) * (1 - m) + ba * m
Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(DST)
print("SAVED", DST, "ground_ratio", round(float(mask.mean()), 3))
