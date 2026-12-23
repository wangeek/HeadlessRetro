# HDcube4Compact 块级替换 ScaleFX 测试（CMDJ2 + SWORD）

问题：HDcube4Compact ×4 能否在**块资产**上直接替换现有的 ScaleFX 9×→Lanczos4×？
本轮只做同规格 4× 的直出对比，不做微调，也不动 SwinIR。

## 样本

* **CMDJ2 — 12 块**：之前 `planar_block_assets/samples` 的 6 个 dialogue_ui + 6 个
  gameplay 样本（所有 state palette 的原生 RGB 由 block index payload 渲染）。
* **SWORD — 17 块**：`memory_assets/native_rgba` 的 10 个不透明全场景块 +
  7 个带 alpha 的稀疏 UI/文字/HUD 块（`eb93c8e616da` 文字、`209e…` 等三块
  216×173 HUD 浮层、`bfb…` 47×173 细条、`aa401…` 256×187 浮层、
  `c8a…` 16×16 图标）。
  12 个 `linear` 变体没有独立 2D block crop，未纳入。
* 不纳入之前误选的 `mb_c8273455ee9e`：它在实际出现的 palette
  (`pal_3dc1427ad5cb`) 下是近乎纯黑的过渡帧（RGB 均值 3.9），不是有效的
  “山景”样本。

完整列表在 `results/hdcube_block_probe/block_probe.json` 的 `samples`。

比较：
* ScaleFX：`structure_backend(native RGB, 4)`（9×→Lanczos4）对 CMDJ2；
  SWORD 使用现有 `hd9/*.png` 的 ScaleFX 9× RGBA → Lanczos4。
* HDcube4Compact：ComfyUI `UpscaleModelLoader` → `ImageUpscaleWithModel`，
  权重 `HDcube_4xHDCube4Compact.pth`，一次直出 4×。
* SWORD 的 alpha：仅用于显示/统计遮罩，按 Lanczos 放大 native alpha；
  HDcube 模型本身处理 RGB。全为 0.57–0.63 s/块（29 个全部 success）。
* 指标：grad = 亮度梯度均值；drift = 把输出 box 缩回原生后与 native 的
  平均绝对 RGB 差（0–255）；SWORD 只统计 alpha>128 的像素。
  更高 grad 不代表更好（可能只是加噪/过锐）。

## 结果总表

| 组 | n | grad 中位 SFX4 → HD4 | drift 中位 SFX4 → HD4 | 结论 |
|---|---:|---:|---:|---|
| CMDJ2 dialogue_ui | 6 | 17.42 → 7.53 | 8.25 → 20.00 | **坏**：4/6 的精细纹样/图标被抹平，偏色大 |
| CMDJ2 gameplay | 6 | 8.19 → 5.76 | 3.89 → 6.67 | 5/6 接近或变锐；1 个（5e506）糊掉 |
| SWORD 不透明场景 | 10 | 7.73 → 8.07 | 4.57 → 8.28 | 大体可用，纹理更干净；但偏色约翻倍 |
| SWORD alpha 浮层/文字/图标 | 7 | 22.66 → 40.16 | 10.63 → 13.96 | 更锐、对比更强；文字仍可读，但整体偏色增加 |

注意 SWORD 全场景块组 `alpha>128` 覆盖率为 1.0（不是浮层）；浮层组覆盖率
2–32%。切分按实际 alpha 覆盖率。

## 坏例（CMDJ2，不能全局替换的直接证据）

以下 5/12 个 CMDJ2 块在 HDcube4Compact 下明显丢失纹理/图案结构，同时颜色
漂移大幅上升（SFX drift 8.2–11.4）：

| block | 尺寸 | grad HD/SFX | drift HD（SFX） |
|---|---:|---:|---:|
| `mb8_ae46436e0afb5640` | 256×40 | 0.37 | 21.10（8.20） |
| `mb8_acd41d47311ab118` | 88×40 | 0.40 | 21.16（8.29） |
| `mb8_4d8504328fd3bed8` | 32×24 | 0.40 | 22.41（8.37） |
| `mb8_fdb7666a29110cab` | 8×16 | 0.56 | 18.91（8.54） |
| `mb8_5e506b092e0217d2` | 256×40 | 0.20 | 26.30（11.36） |

目视：`mb8_ae464...` 的金色花纹被抹成模糊块；`mb8_acd41...` 的重复几何
纹样变成一片灰褐色噪纹；`mb8_4d850...` 的绿色图形边缘糊掉；
`mb8_5e506...` 的条带几乎失去结构。见
`failure_examples_cmdj2.png`（左 ScaleFX4，右 HDcube4Compact4，标注 grad
ratio 和 drift）以及 `sheets/cmdj2_blocks.png` 全 12 块三栏图。

## 没有坏 / 可用的部分

* **SWORD 不透明场景块（10 个）**：HDcube4Compact 的纹理更干净（ScaleFX 的
  卷曲 worm 减少），grad 中位基本持平（7.73→8.07），未见结构塌陷；
  但 drift 中位 4.57→8.28，整体颜色比 ScaleFX 更“重绘”。见
  `sheets/sword_town_blocks.png`、`full_sword_mb_d61f4daa2f53.png`。
* **SWORD UI/文字/图标浮层（7 个）**：grad 从 22.66→40.16，边缘更硬更亮；
  文字（如 `eb93c8e616da`）仍可读且更锐，16×16 图标（`c8a8921d9042`）比
  ScaleFX 更有形。但 `eb93…` 文本 drift 7.0→29.63，颜色改变很大；
  `crop_sword_text_sfx_vs_hd.png` 可见文字对比明显增强。属于“可看但偏重绘”。
* **7/12 个 CMDJ2 块**：grad ratio 0.93–1.84；其中 `fc8a…` 是地面/背景
  条带（drift 0.49→1.35，干净），`ae21…`、`87e4…` 等小平块可替换；
  `70f18…` 320×192 大块 grad 7.9→7.32/drift 3.68→7.82，基本同档。
  但它们不能抵消上面 5 个坏例。

## 结论（能否替代 ScaleFX）

**不能作为所有 CMDJ2/SWORD 块的全局无缝替换。** 理由：

1. CMDJ2 的 5/12 个图案/UI 类块结构被严重抹平、偏色过大（上表）。
2. 即使是可用的部分，HDcube4Compact 的 drift 约为 ScaleFX 的 1.8–2.0 倍；
   它不是 palette-faithful 的放大器，更像“重绘/磨皮”。
3. 在 SWORD 场景块上观感是加分（worm 少、纹理干净），但没到所有块
   都稳定胜出的程度；UI 浮层虽更锐，文本颜色/对比改变明显。

**可作为 selectivity / 下一候选**：把 ScaleFX 保留给 CMDJ2 的 dither/纹样/
UI 小块，HDcube4Compact 只用于 SWORD 场景与 CMDJ2 场景类块；或者做
block 级分类器决定后端。这个“混合后端”尚未实现，本次只测了直出。

另一个结构性事实：HDcube4Compact 固定 **×4**，它和当前 AI8 链中的
`ScaleFX ×2 → SwinIR ×4` 的 ScaleFX 阶段不是同一倍率；要替换成 HDcube
并保持 8×，不能直接接 SwinIR（会变16×）。所以本轮先用同规格 4×
评测它自己是否值得替换 ScaleFX。

## 文件

* `run_hdcube_block_probe.py` — 生成 native、跑 ScaleFX/HDcube、写
  `block_probe.json`（prompt id/耗时/sha/指标）。
* `build_hdcube_block_sheets.py` — 三栏 sheet、失败例 sheet、1:1 细节。
* `results/hdcube_block_probe/native/` — 29 个原生 RGB。
* `results/hdcube_block_probe/scalefx4/`、`hdcube4compact/` — 4× 输出
  （SWORD 浮层另有 `__rgba.png`）。
* `results/hdcube_block_probe/sheets/cmdj2_blocks.png`（12 块三栏）、
  `sword_town_blocks.png`（10 块）、`sword_overlay_blocks.png`（7 块）。
* `failure_examples_cmdj2.png`、`crop_sword_text_sfx_vs_hd.png`、
  `full_cmdj2_*.png`、`full_sword_mb_d61f4daa2f53.png`。
* `block_probe.json`、`probe_stdout.txt`。
