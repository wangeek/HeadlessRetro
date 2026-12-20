import numpy as np
from PIL import Image, ImageFilter

SRC = "/home/gyl/hrc_tools/ComfyUI/input/wuxia_target.png"
DST = "/home/gyl/hrc_tools/ComfyUI/input/wuxia_ground_clean.png"

im = Image.open(SRC).convert("RGB")
a = np.array(im).astype(np.int16)
r, g, b = a[:,:,0], a[:,:,1], a[:,:,2]

# orange / brown dirt mask: red dominant, green mid, blue low
mask = (r > 105) & (r > g * 1.22) & (g > b * 1.05) & (b < 145) & (r - b > 55)

# soften edges of mask so no hard boundary
mimg = Image.fromarray((mask * 255).astype(np.uint8))
mimg = mimg.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(3))
m = np.array(mimg).astype(np.float32) / 255.0
m = np.clip(m, 0, 1)[:,:,None]

# heavily blurred version removes worm patterns while keeping large color variation
blur = im.filter(ImageFilter.GaussianBlur(14))
ba = np.array(blur).astype(np.float32)

out = a.astype(np.float32) * (1 - m) + ba * m
Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(DST)
print("SAVED", DST, "ground_ratio", round(float(mask.mean()), 3))
