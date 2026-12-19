# 放大路线对比实验（2026-12-19）

> **⚠️ 2026-12-19 最新更正**：下文的“架构校正”部分是按旧设计文档推出来的一条**错误回归**——
> 旧设计本身只是未验证方案。任意 32×32 tile 资产库已弃用并清理；当前方向见 [CURRENT_DIRECTION.md](CURRENT_DIRECTION.md)：
> 渲染走整帧 ScaleFX(+可选 VTracer)，资产侧才用 SAM 整帧对象抠图（ID/哈希问题未解）。
> 下文的**放大算法对比数据仍有效**；捆绑“tile 资产必备”的推论请忽略。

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

> **架构校正（后补，重要）**：下面“抠图不是必需”的说法只适用于**整帧预览的 RGB 画质对比**，**不适用于资产提取的主流程**。
> 按 [ARCHITECTURE.md](ARCHITECTURE.md) §2/§7 和 [ASSET_FORMAT.md](ASSET_FORMAT.md) §3，资产库的 `hd/*.png`
> **必须是“已抠出的透明精灵/UI”**（必须带透明通道）；运行期只做“低清块哈希 → 查表 → 叠透明 PNG”；
> Worker `/compile` 的顺序是 **matte@1x → bleed@1x → upscale**。所以**抠图（matte）是设计里必需的一级**，不能删。
> 详见文末“架构校正：为什么抠图是必需资产步骤”。

1. **整帧画质对照的主力：`ScaleFX`（无 matte 整帧）——仅用于比较 RGB 放大器/生成整帧预览，不是资产提取路径。** 它保留了原画的五官、文字、配色；线条圆滑而无幻觉，是最符合“干净简洁矢量平滑线条”的。
   如果想更矢量的观感：**ScaleFX 4× → VTracer spline**（#6）是推荐的双阶组合；VTracer 必须拿到 ScaleFX 的预平滑输出，
   **直接 1× → VTracer（#5）会把文字毁掉**。
2. **xBRZ 4× 是几乎同等好的保守备选**（更快、色数更少，略厚）；如果没有 ScaleFX-rs 二进制，可以先用 xBRZ。
3. **ESRGAN 社区微调不是不能看，但会改细节**：anime6B 最顺眼，却把角色的眼睛抹掉了；NMKD 有伪影。
   只适合“带渐变/立绘”的可选精修分支，不应当默认；需要逐张人工验收（正好可以用 `manual_verified` 锁）。
4. **“真的需要分割+抠图吗？”——仅就“整帧 RGB 放大的画质”而言：不需要**（⚠️ 资产提取必须 matte，见顶部校正）。上表除 #2 外全部是**不分割、不抠图**、直接整帧处理；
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
| **A. 整帧无 matte 放大**（整帧预览/放大器选型用；**不能替代资产库**） | raw frame → ScaleFX / xBRZ / ScaleFX→VTracer / （可选）ESRGAN；产出不透明整帧 HD PNG | #3/#4/#6/#7/#8 |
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

---

## 第二轮：跨图形风格对比（RICHW 头像界面 + moss_knight）+ “毛刺”根因

### 拿到的 RICHW 带头像的界面

用 `hrc rustdos --game-dir work\richw\rustdos\c --bind 127.0.0.1:7802 --game-id richw --boot-ms 2000` 启动 RICHW 的桥，然后用
`scripts/hrc_remote.py` 走真实输入（全程用 rust-dos 的 `/api/input/key`，不是 P图）：

- emu 2000ms：只有背景；7900ms 标题「大富翁環遊世界」出现；15900ms 标题；20900ms 棋盘 +「歡迎進入幻想世界！」；
- 22900ms 出现「請輸入遊戲人數（1~4）」→ `key 1` → step 30 帧 → `key Enter` → step 200 帧；
- **frame 2520（25200ms）：人物头像选择界面**——四个头像（眼镜男 / 红发女 / 刺猬头男孩 / 长发女孩），
  「請第一位遊戲者選擇代表人物及顏色（1～4）」，编号色块 1-4 和底部功能键提示。
- 该帧经 hrc/1 `read_frame` 原样保存为 `work/richw/shot_after_enter2.png`（640×350）；复制为
  `preview/upscale_lab/styles/richw_avatar/raw.png` 与 `preview/upscale_lab/richw_avatar_raw_640x350.png`。
  RICHW 的原生画面是 **640×350 EGA 16 色、含大量有序抖动**；`hrc rustdos` 报 640×350（没有被 2× 放大），桥直接给出该分辨率。
- moss_knight 用 `preview/play/raw.png`（160×120，主游戏画面）与 `preview/title/raw.png`（160×120，标题）；
  4× 目标：RICHW 头像页 640×350 → 2560×1400，两个 moss_knight 帧 160×120 → 640×480。

### 第二轮方法（都在对应原生分辨率上做 4×）

`nearest`、`ScaleFX-rs 9×→Lanczos 4×`、`xBRZ 4×`、`ScaleFX 4×→VTracer spline`、`RealESRGAN_x4plus_anime_6B`（spandrel，CUDA）。
每个风格目录：`preview/upscale_lab/styles/<richw_avatar|moss_play|moss_title>/`：
`raw.png`、`nearest.png`、`scalefx.png`、`xbrz.png`、`vtracer_after_scalefx.png`、`esrgan_anime6b.png`、`overview.png`、`detail_*.png`。
耗时（服务器）：anime6B 在 RICHW 2560×1400 上 **0.34s、峰值 2.59GB VRAM**，在 moss 上 0.14s / 0.17GB；
xBRZ RICHW 0.2s、moss 0.09s；VTracer（对 ScaleFX 4×）RICHW 4.1s SVG + 0.7s raster，moss 0.16s+0.16s。
数据：[styles_results.json](../preview/upscale_lab/styles/styles_results.json)。

### 观察：规律与 SWORD 那张一致，但每个风格的“痛点”不同

| 风格 | ScaleFX / xBRZ | ScaleFX→VTracer | anime6B（社区 ESRGAN） |
|---|---|---|---|
| **RICHW 头像页**（640×350，EGA 16 色 + 大量 1px 抖动） | **最佳保真**：文字、美元数字、头像轮廓清晰圆滑，抖动纹理保留；ScaleFX 与 xBRZ 很接近，ScaleFX 略圆润 | 也很干净，稍更矢量；汉字个别笔画形状更“设计化”，仍可读 | 明显把背景/头发抖动抹成大片色块、发丝变糊；脸更圆滑但**丢掉原有像素纹理**，像现代重绘；文字和数字保留了 |
| **moss_knight 主画面**（160×120，渐变异色天空 + 抖动 + 小精灵） | 优秀：边缘圆滑，dither 保留，有像素画味；两者都稳 | 更 vectory、色块更平；迷你角色的表情/像素细节略被简化 | 天空渐变非常平滑、像重绘的现代插画；dither 消失、云/月亮/角色都换了一种风格；HUD 字形也被重塑 |
| **moss_knight 标题**（160×120，大号字标 + 抖动） | 好：大字标圆滑、抖动保留，清晰 | 好，字标风格更平滑 | 丢掉背景抖动、云等变成光滑色块；字标更粗更圆 |

**结论**：跨三种风格，**`ScaleFX`（或 `xBRZ`）是唯一始终保真、低风险的默认**；`ScaleFX→VTracer` 是干净的矢量变体，
适合想要“平滑线条”的 logo/大色块，但会轻微重设计笔画。**anime6B 的风格漂移随素材而变**：在 SWORD 上抹掉眼睛、
在 RICHW 上抹掉抖动和发丝、在 moss 上把 dither 变平滑渐变：它产出“更好看”的现代 HD，但**不是保真放大**；
只能作为可选精修分支（人工验收后用 manual_verified 锁定）。RICHW 尤其说明：**大量 dither 的 EGA 画面不适合当前 tile/alpha 路线**，
整帧 ScaleFX/xBRZ 会明显更忠实地保留下原画质感。

### “先 upscale 再抠图”的毛刺：是我后处理 alpha 的 bug，已修

你说得对：ScaleFX+Lanczos / VTracer spline 的 RGB 本体没有毛刺。问题出在我生成透明 cutout 的那一步：

```python
# 之前（work/upscale_methods/build_comparison.py）：
mask_hd = mask.resize((W, H), Image.Resampling.BICUBIC).point(lambda v: 255 if v > 127 else 0)
#  ^ bicubic 本来给了软 alpha，我又把它阈值化回 0/255 二值 → 边缘重新变成台阶 = 看到的毛刺
```

**修复**：删掉 `.point(...)`，直接把 bicubic 放大的 mask 当 alpha（0..255 soft alpha）。
100 万像素的 cutout 里，之前 alpha 只有 2 个级别（0/255）；现在 **172 个 alpha 级别、10,779 个半透明像素**；
重新生成的 `preview/upscale_lab/anime6b_then_matte_checkerboard.png`、`esrgan_anime6b_then_matte_mask1.png`、
`scalefx_then_matte_mask1.png`、`vtracer_after_scalefx_then_matte_mask1.png` 边缘已平滑。
对照图：[preview/upscale_lab/matte_soft_vs_hard.png](../preview/upscale_lab/matte_soft_vs_hard.png)
（左 = 旧的硬阈值毛刺，右 = 修复后的软 alpha）。

注意：软 alpha 解决的是台阶/毛刺；如果 upscale 后的 alpha 直接取整帧放大的 RGB，半透明边缘仍可能带出原本的背景色
（“彩色描边”）。要消掉它需要在 HD 上做去污/premultiply 或先求干净 matte；那是下一步可选精修。就你指出的“毛刺”而言，
**放大器的 RGB 没有退步，确实是我阈值化 alpha 的错，已更正并重生成。**

---

## 第三轮：rjalfa/depixelize 矢量化 & 抠图模型选择 / 羽化 / 确定性差分

### 1) `https://github.com/rjalfa/depixelize`（C++，GPL-3.0，Depixelizing Pixel Art）

在服务器上 `cmake -DCOMPILE_OPENGL=OFF` 构建出 `depixelize-svg`（1 分钟级）。用法：PNG→BMP → `depixelize-svg in.bmp out.svg` → cairosvg 放大 4×。

| 输入 | 结果 | 耗时 / 产物大小 | 观感 |
|---|---|---|---|
| SWORD `raw.png` 320×200→1280×800 | ✅ 成功：[depixelize_sword_4x.png](../preview/upscale_lab/depixelize_sword_4x.png) | 1.32s，SVG **29.7MB** | 线条平滑、像真的 B-spline 矢量；与 ScaleFX/VTracer 接近。缺陷：衣服/地面有少量白色散点/虚线状瑕疵（Voronoi/spline 伪影） |
| RICHW 头像页 640×350→2560×1400 | ✅ 成功：[styles/richw_avatar/depixelize.png](../preview/upscale_lab/styles/richw_avatar/depixelize.png) | 5.01s，SVG **113MB** | 屏显非常干净（文字/头像圆滑），同样有零星小瑕疵；SVG 体积夸张，批量不现实 |
| moss_knight play / title 160×120 | ❌ `depixelize-svg` 返回 **-11 (SIGSEGV)**，0.2s | 无输出 | 这个 C++ 实现不稳定，小图直接崩 |

**结论**：它是真正独立的“像素→B-spline 路径”路线，**值得保留为可选矢量工具**（尤其大色块 UI/大字），但对
moss 这类小图崩溃、SVG 体积巨大（100MB 级），不能作为默认；目前默认仍推荐 **ScaleFX / xBRZ** 或
**ScaleFX→VTracer**。之前试的纯 Python `depixelizer` 在真实帧抛异常，是没有补丁；rjalfa 版本能跑，但稳定性/体积是代价。

### 2) 抠图：其它可选模型

- **SAM 2.1 Hiera-small（`facebook/sam2.1-hiera-small`，Apache-2.0，ungated，184MB）已在服务器实测**：
  `Sam2Model` + `Sam2Processor`（transformers 5.27.1）用 box prompt（SAM3 给的骑士 bbox [113,25,233,139]）→ 3 个 mask，
  IoU 预测 0.648 / **0.9346** / 0.9204，最佳面积 5234 px；与 SAM3-LiteText 的 mask（面积 5398）**IoU 0.9098、逐像素一致率 99.22%**；
  单次 forward **0.35s**（模型加载 0.3s）。**SAM 2.1 没有文本 prompt**（要框/点/掩码），但有视频流式记忆（未测）；可作为免 gated 的强 fallback。
  输出：[preview/upscale_lab/sam21_box_main_mask_1.png](../preview/upscale_lab/sam21_box_main_mask_1.png)。
- SAM 3.1 官方仍是 gated（未拿到 token）；SAM3-LiteText-S0 则仍是**唯一带文本概念 prompt**、已在用且工作良好的模型。
- BiRefNet / RMBG-1.4 / IS-Net 为通用前景分割（并非 promptable 概念/实例分割，且各有自定义加载代码）；**本轮未实测**。
  它们适合“中心主体/整图抠前景”，不适合“从多角色场景里点名一个角色”。
- 结论：**保留 SAM3-LiteText 作为文本 prompt 首选，SAM2.1 作为免文本/框选 fallback**。如果想试 BiRefNet，下一步可做一个 box/自动显著性的对比。

### 3) 确定性提取（零 AI）——用户建议的可行性

- 已经把 **帧间差分 + 时间中值背景** 加进 `worker/hrc_worker/matte.py`：
  `median_background(frames)` + `diff_alpha(frame, background, tolerance=8)`（均为 HxW 浮点 0/1 alpha，原始低清、1px 硬边）。
  用 SWORD 的真实帧 `captures/sword_idle/frame_0000.png` vs `frame_0211.png` 跑通：changed pixels **12626 / 64000**，
  见 [preview/upscale_lab/diff_matte_demo.png](../preview/upscale_lab/diff_matte_demo.png)（左：新帧；中：差分 mask；右：透明 cutout）。
  这帧的差分是“黑屏→漢堂 logo/文字”的切换（不是移动精灵），只证明机制；对**静止背景+移动角色**它是零 AI、零毛边 1px 的。
  另外现有 `matte.extract_matte` 本来就是“边界主色泛洪(连通域)”的确定性路线，已在 native/moss 管线里。
- **羽化**：新加 `feather_alpha(alpha, sigma=0.8)`（Pillow GaussianBlur）。当前 upscale-then-matte 的 soft alpha 已有 **172 级 / 10,779 半透明像素**；
  如果模型 mask 原本是二值，可做 `threshold→网格吸附→bicubic/Gaussian feather`（Gaussian sigma 0.5–1.5）。
- 按用户的三级策略：**A 差分/颜色连通域（零 AI）→ B 需要时 SAM（文本/框选）→ C 输出 alpha 后再平滑/矢量化**。
  当前 `hrc sam-ingest` 的 SAM 是整帧 prompt→mask；`matte.py` 新函数尚未接进 HTTP/CLI，但测试通过（worker 20 tests）。
- 网格吸附：SAM 输出的 mask 原生就是 1× 像素网格；不需要再 snap。若把图先 Nearest 放大 4× 再送模型，mask 回原网格后可以再走同一
  bicubic alpha 上采样（本次未做该“先放大再推理”的双倍开销版本；SAM3-LiteText 在原生 320×200 已可给出 0.785–0.914 的准确 mask）。

### 当前模型/工具取舍

| 需求 | 建议 |
|---|---|
| 带文本 prompt 找角色/概念 | **SAM3-LiteText-S0**（ungated；已验证） |
| 有框/点（或可从前一步得到 bbox） | **SAM2.1 Hiera-small**（Apache-2.0；已验证 IoU 0.91 对 SAM3） |
| 80% 静止背景+移动精灵 | **frame diff / 时间中值**（新 helper；零 AI） |
| 边界硬色、UI 图标 | **确定性边界泛洪 / 调色板连通域**（已有 `extract_matte`） |
| 需要羽化/软边 | soft alpha + `feather_alpha`（sigma 0.5–1.5） |

---

## 架构校正：为什么抠图是必需资产步骤

这是我此前结论说错的地方：把“整帧 RGB 画质对比”的结果写成了“抠图不需要”，忽略了资产库的交付物是**可复用透明精灵**。

设计文档的硬约束：

- [README.md](../README.md) 第 1 节：目标就是“**低清像素块哈希 → 透明高清 PNG 查表叠画**”。
- [ARCHITECTURE.md](ARCHITECTURE.md) §2 流水线 `[3] Worker /compile`：**matte@1x → bleed@1x → upscale → RGBA PNG**；
  §7：1× 抠图后 `bleed_colours` 把透明区填成最近前景色，这样放大后的半透明边缘不会带背景色（无彩边）。
- [ASSET_FORMAT.md](ASSET_FORMAT.md) §3：`hd/<hash>.png` **必须带透明通道**，内容是“**已抠出的透明精灵/UI**”；
  `alpha_coverage` 是每条的正式字段；背景块被抠成全透明允许。运行期是逐块 source-over 叠到 nearest 底图上。
- 之前“先 upscale 再 matte”的示例（`*_then_matte_mask1.png`）只适合用来比较 mask/alpha 的表现；
  它**违背 1× bleed 的设计**：半透明边会带原背景色（彩边）；更不能拿“整帧不抠图”来替掉资产库。
- 跨块边界的精灵可能 1px 缺口，是文档已经写明的已知折衷；要解决需相邻块联合抠图/重叠 tile（ROADMAP）。
  `hrc sam-ingest` 目前用**整帧 SAM mask 再切 tile**，比每块独立泛洪更不容易在 tile 边界断线，这个方向要保留。

**修正后的流水线选型（资产提取为主）**：

1. **必须保留 matte 阶段**：tile → 1× matte。
   - 简单边界/纯色 UI：确定性边界泛洪（现有 `extract_matte`）或帧差（有静止背景时）；
   - 复杂/多实体/文本提示：SAM3-LiteText-S0 整帧 mask → 每 tile alpha（`hrc sam-ingest`）；
   - box/点选：SAM2.1 Hiera-small fallback；
   - 低清 alpha → `bleed_colours@1x` → **不再阈值化**的 bicubic/高斯软 alpha；
2. **RGB 放大可以引入本次选出的 ScaleFX/xBRZ**，但要在 **matte+bleed@1x 后的 RGBA 小图上**再测（xBRZ 声明支持 alpha；
   ScaleFX-rs 接受 RGBA，但透明边缘表现未验证；VTracer 只提供 RGB，最终 alpha 仍应来自 native）。这是下一步要做的事，
   不能拿“整帧无 matte”的对比直接替换 `/compile`。
3. **整帧 ScaleFX/xBRZ/VTracer**只做为：RGB 放大算法选型、整帧预览/对照、或未来“整帧 HD 参考图”；**不是资产库的替代品**。
4. 因此最终结论改为：**matte 是必需的；抠图模型（文本 prompt → SAM3-LiteText，box → SAM2.1）是复杂游戏帧的核心工具**；
   确定性帧差/泛洪是首选的低成本分支，不能覆盖全部场景。

---

## 实现状态（2026-12-19 续）：matte-first 资产链已接入 xBRZ / ScaleFX

> ⚠️ **已撤回**：这一节的 tile 资产链实测（`assets/SWORD` 的 23 个 sam3+scalefx + preview/sword_scalefx 等）
> 已在用户指示下删除/回退；tile 资产库设计被否。下面只保留为历史记录。见 [CURRENT_DIRECTION.md](CURRENT_DIRECTION.md)。

- `worker/hrc_worker/backends.py` 新增 `xbrz_upscale` / `scalefx_upscale`，`/health` 增加 `xbrz`、`scalefx` 两项可用性；
  `pipeline.py` 的 `SUPPORTED_BACKENDS` 加入这两个值。Stage 顺序仍是 `extract_matte (含 precut alpha) @1x → bleed → upscaler`
  ——**不是无 matte 整帧**。输入给放大器的 RGBA 用 `matte.rgb`（已 bleed）而不是 `to_rgba()`（它会清零透明 RGB）。
- 二进制：服务器 worker/bin/ 下 `xbrz_driver`、`scalefx-rs`；查找顺序 `HRC_XBRZ_BIN`/`HRC_SCALEFX_BIN` → worker/bin → PATH；
  缺二进制或失败→回退 native（notes 记录原因）。xBRZ 仅支持 2..6×；ScaleFX 始终输出 9× 再 Lanczos 到目标倍率。
- CLI：`hrc sam-ingest ... --upscaler scalefx|xbrz|native|vtracer`（默认 native）。
  实测 main library `assets/SWORD`：**23 个 `sam3_litetext+scalefx` + 338 个 `native`**（3 帧，8 masks，46 tile claims，
  written 26 / unchanged 20 / failed 0）；`hrc overlay` → **tile hits 140/140 (100%)**，输出 `preview/sword_scalefx/hd.png`。
  同批 xBRZ 预览留档 `preview/sword_xbrz/hd.png`（后又被 scalefx 覆盖前生成，独立目录）。
- 性能（Worker `worker.elapsed_ms` 均值，同批 32×32 SAM 前抠 tile）：native **4.6ms**、ScaleFX **10.3ms**、xBRZ **76.9ms**；
  3 帧 sam-ingest 墙钟：scalefx 3.4s（暖机） / xbrz 9.8s。
- 单元测试 worker 20 项通过；Rust `cargo build --release --offline -p hrc-cli` 成功。
