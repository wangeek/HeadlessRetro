import numpy as np
from PIL import Image, ImageFilter
SRC = "/home/gyl/hrc_tools/ComfyUI/output/wuxia_final_hd_00001_.png"
DST = "/home/gyl/hrc_tools/ComfyUI/output/wuxia_final_grain.png"
im = Image.open(SRC).convert("RGB")
a = np.array(im).astype(np.int16)
r,g,b = a[:,:,0],a[:,:,1],a[:,:,2]
mask = (r > 105) & (r > g*1.22) & (g > b*1.05) & (b < 150) & (r-b > 55)
mimg = Image.fromarray((mask*255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1))
m = np.array(mimg).astype(np.float32)/255.0
rng = np.random.default_rng(20261220)
h,w = mask.shape
# fine speckle + coarse mottling
fine = rng.normal(0, 7.0, (h,w)).astype(np.float32)
coarse = rng.normal(0, 5.0, (h//8, w//8)).astype(np.float32)
coarse = np.array(Image.fromarray(coarse).resize((w,h), Image.Resampling.BICUBIC)).astype(np.float32)
noise = (fine + coarse)[:,:,None] * m[:,:,None]
out = a.astype(np.float32) + noise
Image.fromarray(np.clip(out,0,255).astype(np.uint8)).save(DST)
print("SAVED", DST)
