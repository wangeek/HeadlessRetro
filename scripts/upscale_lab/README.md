# upscale_lab — “像素画 → 干净矢量平滑 HD” 对比实验

输入固定为 `preview/sword_sam/raw.png`（SWORD 30000ms 插画对话页，320×200，95 色），输出对比为 1280×800。
实验结果、逐项观感与结论见 [docs/UPSCALE_LAB.md](../../docs/UPSCALE_LAB.md)；产物在 `preview/upscale_lab/`。
这里保留全部方法脚本与源码，方便以后在 Worker 里任选/再加方法。

| 文件 | 作用 |
|---|---|
| `vtracer_compare.py` | 服务端（有 vtracer+cairosvg）：1× VTracer 直转；ScaleFX 9×→4× → VTracer。输入 `raw.png`、`scalefx_x3.png`，输出 `out/*.png` + `.svg` |
| `esrgan_compare.py` | 服务端（torch+spandrel）：加载 `models/diffusion_pytorch_model.safetensors`（anime6B）与 `models/4x_NMKD-Superscale-SP_178000_G.pth`，输出 `out/esrgan_*_4x.png` |
| `xbrz_driver.cpp`, `xbrz/` | xBRZ C++ reference（从 atheros/xbrzscale 取；GPL-3.0 文件头）；driver 输入 RGBA raw bytes，`factor`=4 → RGBA raw bytes |
| `scalefx-rs/` | chrishulbert/scalefx-rs（MIT）的源码副本（含 `Cargo.toml` 与空 `[workspace]`）；CLI `cargo build --release --offline` → `target/release/scalefx-rs.exe raw.png out.png` 输出 9×（`scale9x`）；再 LANCZOS 到 4× |
| `build_comparison.py` | 本地 Pillow：组装 overview / detail crops / metrics.json；生成 `*_then_matte_mask1.png`（需要 `work/sam_worker_test/character_mask_1.png`） |

## 复现命令（本次实际做法）

本地 Windows：

```powershell
# ScaleFX-rs（放在 work/upscale_methods/scalefx-rs 试；scripts/upscale_lab/scalefx-rs 是源码副本）
cd scripts\upscale_lab\scalefx-rs
cargo build --release --offline
.\target\release\scalefx-rs.exe ..\..\..\preview\sword_sam\raw.png ..\..\..\work\upscale_methods\out\scalefx_x3.png
# 再把 out/scalefx_x3.png 放到服务器 upscale_cmp/ 下的同名文件后运行 vtracer_compare.py
```

GPU 服务器（`gyl@172.17.10.17`，`~/hrc_tools/samenv`，torch 2.11.0+cu128）：

```bash
# 依赖（已装）：vtracer cairosvg scipy svgwrite pypng opencv-python-headless spandrel
cd ~/hrc_tools/upscale_cmp            # raw.png / scalefx_x3.png 放在这里
~/hrc_tools/samenv/bin/python vtracer_compare.py
~/hrc_tools/samenv/bin/python esrgan_compare.py

# xBRZ
cd xbrz && g++ -O3 -std=c++17 -o xbrz_driver xbrz_driver.cpp xbrz.cpp
python - <<'PY'
from PIL import Image; import numpy as np, subprocess
a=np.asarray(Image.open('../raw.png').convert('RGBA')).copy(); a.tofile('/tmp/in.rgba')
subprocess.run(['./xbrz_driver','/tmp/in.rgba','/tmp/out.rgba','320','200','4'],check=True)
o=np.fromfile('/tmp/out.rgba',dtype=np.uint8).reshape(800,1280,4); Image.fromarray(o).save('../out/xbrz_4x.png')
PY
```

模型权重（HF 镜像 `HF_ENDPOINT=https://hf-mirror.com`，用 `huggingface_hub.hf_hub_download`）：

- `hlky/RealESRGAN_x4plus_anime_6B` → `diffusion_pytorch_model.safetensors`（17,888,804 B；该 repo 也有 fp16 9MB）
- `gemasai/4x_NMKD-Superscale-SP_178000_G` → `4x_NMKD-Superscale-SP_178000_G.pth`（66,958,607 B）

## 试过但未成的

- **Kopf-Lischinski / depixelize**：`vvanirudh/Pixel-Art`（纯 Python，GPL-3.0；PyPI `depixelizer` 直接 pip build 失败：sdist 少 `VERSION` 文件）。
  直接从 repo 的 `src` 用 PYTHONPATH 调 `Depixelize(raw_rgb.png, outdir).run()`：在 320×200 真实帧上
  抛 `AssertionError: Unexpected diagonal format`（它只接受 RGB；对复杂抗锯齿图不支持）。没有可用输出，未选作默认。
- **4x_PixelArt**：在 hf-mirror 的 model search 没有搜到同名权重（2026-12-19）。**Anime4K** 只有 GLSL/训练代码，没接。**ControlNet** 没做。

## 结论一句话

**整帧无 matte 的 `ScaleFX`（或 `xBRZ`）是最稳的保真路线；`ScaleFX→VTracer spline` 是更“矢量”的变体；
直接 1×→VTracer 会把文字毁掉；anime6B 有现代 HD 感但会抹掉角色眼睛；NMKD 有伪影。**
分割/抠图对整帧画质不是必需；它只在需要透明、可复用的 sprite 资产时才有意义（可以做 “先 upscale 再加 SAM alpha”）。

## 第二轮（跨风格）文件

第二轮在 `RICHW 头像页` + `moss_knight play/title` 上重复对比（结果 `preview/upscale_lab/styles/`）：

- `make_4x.py` —— 本地把 ScaleFX 9× 结果 Lanczos 到 4×（三张图：`work/upscale_lab_inputs/*_raw.png`）。
- `styles_server.py` —— 服务器：raw→xBRZ 4×、raw→anime6B（spandrel）、scalefx4x→VTracer；写 `styles_results.json`。
- `build_style_sheets.py` —— 本地生成每个风格的 `overview.png` 与 `detail_*.png`。
- `matte_alpha_compare.py` —— 重生成并对比 **hard alpha（旧 bug）vs soft bicubic alpha（修复）** → `preview/upscale_lab/matte_soft_vs_hard.png`。
- 输入在 `work/upscale_lab_inputs/`；其中 `richw_avatar_raw.png` = `work/richw/shot_after_enter2.png`（用 rust-dos 真实输入 `key 1 → Enter` 后 frame 2520 的 640×350 截图）。
