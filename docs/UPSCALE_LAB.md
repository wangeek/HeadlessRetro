# 放大路线对比实验（2026-12-19）

输入：**`preview/sword_sam/raw.png`** —— SWORD 30000ms 插画对话页，320×200 RGBA（不透明全帧，95 种颜色）。
目标：**1280×800（4×）**。所有实验文件在 `preview/upscale_lab/`；脚本/源码在 `scripts/upscale_lab/`（另有原始工作副本 `work/upscale_methods/`）。

- 总览：[preview/upscale_lab/overview.png](../preview/upscale_lab/overview.png)（8 条路线缩略图）
- 1:1 局部：[detail_face_sword.png](../preview/upscale_lab/detail_face_sword.png)、[detail_text.png](../preview/upscale_lab/detail_text.png)
- 每个方法的 1280×800 全图：`preview/upscale_lab/<名字>.png`

## 结果一览

| # | 方法 | 做法（本次实测） | 耗时 | 唯一 RGBA 色数 | 观感（对这张帧） |
|---|---|---|---|---|---|
| 1 | `nearest` | 4× 最近邻 | — | 95 | 方块硬边，基线 |
| 2 | `current_hrc_tile_sam` | 现管线：32×32 tile + SAM alpha、每 tile 独立平滑 → 叠回（`preview/sword_sam/hd.png`） | 合成 16.7ms/帧 | 1932 | 与 nearest 几乎一样，只有边缘微平滑；**不明显** |
| 3 | `scalefx` | ScaleFX-rs `scale9x`（2880×1800）→ LANCZOS 缩回 1280×800 | 未精确计时（本地 Rust CLI，<1s 量级） | 19483 | **最稳**：线条圆滑、色块保持原样，人物五官/文字保留；略软 |
| 4 | `xbrz` | xBRZ C++ reference `scale factor 4`（ARGB） | **0.11s** | 2003 | 与 ScaleFX 接近，较保守、稍厚；也是很稳的保真选择 |
| 5 | `vtracer_direct` | VTracer 1.0 直接对 1× RGBA → SVG spline → cairosvg 4× | 58ms + 95ms | 13310 | **差**：文字变成乱码块，形状被“融化” → 印证建议：不能直接喂 1× |
| 6 | `vtracer_after_scalefx` | ScaleFX 9×→4× → VTracer → SVG → 光栅 1280×800 | 0.14s + 1.11s + 0.39s | 23364 | 最“矢量平滑”且文字仍可读；轮廓比 ScaleFX 更 stylized，内部色块简化一些 |
| 7 | `esrgan_anime6b` | spandrel 载入 `hlky/RealESRGAN_x4plus_anime_6B`（17.9MB），CUDA bf16…实际为模型默认 dtype | **0.24s** 推理，峰值 0.75GB | 87093 | 最圆滑、现代 HD 感；但**骑士的眼睛被抹平/改成闭眼**，像“重画过” → 有塑料化/细节改写风险 |
| 8 | `esrgan_nmkd` | spandrel 载入 `gemasai/4x_NMKD-Superscale-SP_178000_G`（67MB） | **0.15s**，峰值 0.8GB | 198645 | 锐但边缘有细碎伪影/厚边，观感不如 3/4/6 |
| — | `depixelizer` (Kopf-Lischinski) | `vvanirudh/Pixel-Art` 纯 Python 实现（GPL-3.0） | 运行失败 | — | 对 320×200 真实帧抛 `AssertionError: Unexpected diagonal format`（实现只适合干净、低色数像素画；SWORD 有抗锯齿渐变）。未拿到输出，**不建议作为默认** |
| — | `4x_PixelArt` / `Anime4K` / ControlNet | — | 未测 | — | HF 上没搜到名为 `4x_PixelArt` 的权重；Anime4K 是 GLSL 没有现成 ONNX/PyTorch 管线；ControlNet 未做（可选分支，先不引入） |

数据文件：[preview/upscale_lab/metrics.json](../preview/upscale_lab/metrics.json)。
耗时是同一台 RTX 4060 8GB 服务器（torch 2.11.0+cu128, spandrel 0.4.2, vtracer 1.0.0）实测的推理/矢量化时间；不含首次模型加载。
（ESRGAN 两款模型只处理 RGB；若输入带 alpha 需另处理 alpha——见下。）

## 结论与建议

1. **默认主力：`ScaleFX`（无 matte 整帧）。** 它保留了原画的五官、文字、配色；线条圆滑而无幻觉，是最符合“干净简洁矢量平滑线条”的。
   如果想更矢量的观感：**ScaleFX 4× → VTracer spline**（#6）是推荐的双阶组合；VTracer 必须拿到 ScaleFX 的预平滑输出，
   **直接 1× → VTracer（#5）会把文字毁掉**。
2. **xBRZ 4× 是几乎同等好的保守备选**（更快、色数更少，略厚）；如果没有 ScaleFX-rs 二进制，可以先用 xBRZ。
3. **ESRGAN 社区微调不是不能看，但会改细节**：anime6B 最顺眼，却把角色的眼睛抹掉了；NMKD 有伪影。
   只适合“带渐变/立绘”的可选精修分支，不应当默认；需要逐张人工验收（正好可以用 `manual_verified` 锁）。
4. **“真的需要分割+抠图吗？”——对整帧画面：不需要。** 上表除 #2 外全部是**不分割、不抠图**、直接整帧处理；
   其结果比当前 tile+alpha 路线明显好得多。整帧直接放大还能保留跨物体的光影/文字上下文。
   - **需要透明 sprite 时**才做 alpha：
     - `upscale 之后再加 alpha`：已经产出例子 —— `esrgan_anime6b_then_matte_mask1.png`、`scalefx_then_matte_mask1.png`、
       `vtracer_after_scalefx_then_matte_mask1.png`、`anime6b_then_matte_checkerboard.png`；用 HD 分辨率的 SAM mask（3×4 小图 mask 经 bicubic 放大到 1280×800 再阈值化）。
       这样不会让低清 matte 影响高清颜色。当前例子是二值 alpha；正式版可把 mask 放大成软 alpha。
     - 或者 **先在高清上做 SAM/概念 matte**（我们已有 `/sam3/matte` 接口——它本来就支持整帧 PNG）。
   - 保留 alpha/matte 管线的意义在于**资产独立性**（一个 sprite 可在不同背景上复用/叠画），不是放大质量的必要条件。
5. **当前 hrc 的 tile（32×32）+ SAM alpha + 每 tile 各自平滑** 的结果（#2）比 nearest 的提升非常有限——因为损失了上下文，
   且每个 tile 的 alpha 边缘单独圆角。本次结果进一步说明它不适合作为整帧 HD 的默认方案。

## “分割/不分割”的几种可保留模式

| 模式 | 说明 | 本次证据 |
|---|---|---|
| **A. 整帧无 matte 放大**（建议默认） | raw frame → ScaleFX / xBRZ / ScaleFX→VTracer / （可选）ESRGAN；产出不透明整帧 HD PNG | #3/#4/#6/#7/#8 |
| B. 先放大再加 alpha（upscale-then-matte） | 整帧用 A 放大，再用 SAM（或别的方法）的 mask 在高清上加 alpha，导出透明 PNG | `*_then_matte_mask1.png` |
| C. 先 matte 再放大（旧路线） | 低清先切出 RGBA → 放大；对应现有 `worker` 的 native / sam 路径 | 当前 `preview/sword_sam/hd.png`（#2） |
| D. 保留 tile overlay | 运行时哈希查表、tile 重建；兼容旧运行期 | `assets/SWORD`、`hrc overlay` |

> 目前 **A/B 只完成了实验脚本与产物**；worker/CLI 的 `/compile` 仍是旧的 tile 路径。
> 下一步若认可 A，最自然的是加一个“整帧 HD 资产”路径：整帧 hash → 1 张 1280×800 PNG（不需要 alpha），运行时整帧查表；
> 既不走 tile，也不做 matte。脚本在 `scripts/upscale_lab/`，可直接复用。

## 复现

详见 [scripts/upscale_lab/README.md](../scripts/upscale_lab/README.md)。要点：
- ScaleFX-rs（MIT）：`cargo build --release --offline` → `scalefx-rs raw.png out.png`（输出 9×；再 Lanczos 到 4×）。
- xBRZ：`g++ -O3 -std=c++17 -o xbrz_driver xbrz_driver.cpp xbrz.cpp`（GPL-3.0 派生源码，仅研究用；`xbrz_driver raw.rgba out.rgba 320 200 4`）。
- VTracer：服务端 `~/hrc_tools/samenv`（vtracer 1.0.0 + cairosvg 2.9.1），`vtracer_compare.py`。
- ESRGAN：服务端 spandrel 0.4.2 + 下载到 `upscale_cmp/models/` 的两个权重，`esrgan_compare.py`。
- 对比图：`build_comparison.py`（本地，需要 Pillow）。
