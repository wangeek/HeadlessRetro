# HDcube (Venomalia/HDcube) 考察 — 能否直接用 / 当 teacher / 微调

考察对象：<https://github.com/Venomalia/HDcube>，main @
`3c54c279db572a22c80f341aeedf6639c39ad238`（2026-10-31，最后提交
"Add HDcube 4 digital upscaling models"）。

> 结论先行：**能直接用，而且 `HDcube4Compact` 的 4× 输出在我们两张
> CMDJ2 / SWORD 上比 ScaleFX 更干净，文字也没被毁。** 它是开源仓库里
> 最强的候选，但它**不能给 SwinIR 当预训练权重**（架构不同）；
> 若要用它训练 SwinIR，正确说法是“用它生成 pseudo-HR labels，蒸馏 /
> 监督微调官方 SwinIR-S”。另外 HDcube4Compact 只有 **0.62M 参数**，
> 比 SwinIR-S 的 4.17M 还小，若直接质量达标，不一定值得再蒸馏一个大
> 4 倍的 student。完整 4xHDCube4（非 digital、A/B 两个权重）只在
> Ko-fi supporters 链接里，仓库里没有；本次测试的都是仓库内可下载权重。

## 1. 仓库实际提供什么

仓库只有 42 个文件：README、LICENSE、`.pth` 权重和 Previous Iterations。
**没有训练脚本、没有数据、没有 config、没有 preprocessing 代码、
没有评估脚本**。README 只有每代模型的元数据：

* v3: ESRGAN / RRDBNet，500k iter，batch 6，HR_size 128，dataset 20k。
* v4: Real-ESRGAN，400k（A）/ 500k（B）iter，HR_size 128，dataset
  100k+ / 50k+；**v4 的 A/B 非 compact 权重不在仓库**，README 的下载
  链接指向 Ko-fi supporter。
* v4Compact: Real-ESRGAN Compact，400k iter，batch 8，HR_size 128，
  dataset 2,000,000。
* v4Digital: A/B，RRDB/ESRGAN 16.7M 参数，400k iter，A 更细更软（适合
  DDS/GIF/dither），B 更粗更锐（适合 PNG/JPG）。
* v4DigitalCompact: DAT，572k 参数，处理 PNG/JPG，README 说能去 50%
  质量 JPEG 伪影。
* 2xHDCubeCompact: Real-ESRGAN Compact，2×，500k iter，600k 参数。
* 训练数据描述只有一句 “artifact free textures and photos (stone, wood,
  metal, clothes, plants, characters, FX)”——**数据本身不在仓库**，
  “artifact free” 更像是干净 HR 源再人工加压缩/调色板退化，而不是
  拿来给我们当数据集。

### License（<https://github.com/Venomalia/HDcube/blob/main/LICENSE>）

* 可原样使用、复制、再分发，商用/非商用都可，保留版权与许可。
* 模型输出（放大后的图片）没有版权限制。
* **允许 fine-tune/adapt 做 derivative works**，但原始模型文件要保持
  不变；未经许可不得“永久修改或覆盖原权重后分发”。
* 因此我们生成自己的衍生 checkpoint 没问题（保留原权重不变，带
  license notice）；不要把它当成普通 Apache/MIT 代码，更不要用原权重
  名发布改过的权重。

## 2. 实际测试：ComfyUI 直接推理

测试脚本：`work/ai_lab/run_hdcube_probe.py`、`analyze_hdcube_probe.py`。
拿到 6 个权重（SHA256 见 `results/hdcube_probe/weights_sha256.json`）
上传到 ComfyUI `models/upscale_models/HDcube_*.pth`，走
`UpscaleModelLoader → ImageUpscaleWithModel → SaveImage`（spandrel）。

* 4 个输入与 SwinIR probe 相同：SWORD frame 7040、SWORD block d61、
  CMDJ2 state0050（palace/dialogue）、CMDJ2 state0307（grass/gate）。
* 5 个 4× 模型 × 4 输入 = 20 张，外加 2×Compact × 4 输入 = 4 张，
  全部 ComfyUI `success`。
* 输出在 `results/hdcube_probe/outputs/`；指标见 `analysis.json`，
  contact sheets 为 `compare_models_<stem>.png`。
* HDcube4Compact 对 state0307 重跑一次：**pixel-identical**（max diff 0）。
* 运行时间（320×200→1280×800，圆整）：HDcube4Compact 0.59–0.61 s；
  DigitalCompact 0.64–1.16 s；Digital-A 0.63–1.26 s；Digital-B
  0.59–1.12 s；HDcube3 0.59–1.13 s；2×Compact 0.58–0.60 s。
* PyTorch 2.6 safe `torch.load` 对 v3 的 `typing.OrderedDict` 和
  2×Compact 的 `params/params_ema` 报错：在服务器重存了
  `_safe.pth`（v3 用 plain state dict；2×Compact 选了 `params_ema`）
  后 ComfyUI 正常加载。其他四个 4× 模型无需转换。不是权重损坏。

### 视觉 / 指标结论

| 模型 | 参数量 | 4× 320×200→1280×800 | 我们的观察 |
|---|---:|---:|---|
| HDcube4Compact | 621,424 | ~0.60 s | **首选**。grass/stone 的 ScaleFX 式卷曲 worm 被抹平为细颗粒/更干净纹理；屋顶瓦片、叶片最干净；中文标题仍可读，笔画更柔（白边 halo 比 ScaleFX 明显）；比 ScaleFX 更“重绘”一点。 |
| HDcube4Digital-A | 16,697,987 | ~0.63–1.26 s | 更软、更“finish”的风格；文字不坏；纹理细节偏少。可作柔和 teacher / 与 4Compact blend 的候选。 |
| HDcube4DigitalCompact | 572,766 | ~0.64–1.16 s | 在 grass/stone 上出现规律纹/虫形图案，颜色漂移最高（~11/255）；不适合我们的像素画。 |
| HDcube4Digital-B | 16,697,987 | ~0.59–1.12 s | 更锐但草地/石面起颗粒，标题边缘裂纹；拒绝。 |
| HDcube3 | 16,697,987 | ~0.59–1.13 s | 与 B 类似的噪点/金色碎屑，拒绝。 |
| 2xHDCubeCompact | 600,652 | ~0.58–0.60 s | 2× 结果比 ScaleFX2 更干净（同一 state307 目视），可作为 2× 第一段替代候选；尚未做下游全量验证。 |

说明：边缘密度/平均梯度**只是辅助**。例如 sword frame 上 HDcube4Compact
mean_grad 12.78 / edge 0.274，ScaleFX 8.84 / 0.231；raw SwinIR
18.39 / 0.441。数值更高不等于更好，HDcube4Compact 的收益是“卷曲
纹理减少 + 结构保留”，不是单纯锐化。

同一输入 vs 基线（详见 `analysis.json`）：
* 4Compact 的 mean absolute color drift vs native box-avg 在四张上
  8.40 / 8.40 / 4.26 / 5.10（ScaleFX 约 4.3–4.7；raw SwinIR 1.8–4.6）。
  它**改色比 ScaleFX 多**，如果调色板严格一致，需要约束/验收。
* 4Digital-A 的 drift 约 7.0 / 9.2 / 3.4 / 4.8；也是偏重绘。
* 2×Compact 同样没有做 palette 约束，用于 teacher 时要注意。

### 直接接上我们的 8× 链路：SFX2 → HDcube4Compact

在 4 个样本上又测了 `ScaleFX 2× → HDcube4Compact ×4`（=8×，无 down）：
2560×1600（block 1408×1152），ComfyUI 0.57–1.14 s/帧；对比
`SFX2 → SwinIR-S ×4` 的 2.1 s/帧更快。
* 相对 SFX2→Lanczos8 ref：平均绝对差 3.56–7.16/255；梯度略高。
* 相对 SFX2→SwinIR8：平均绝对差 2.84–5.49/255，grad 略高
  （例如 state307 3.55 vs 2.97）；两者是同档但风格不同。
* 目视：HDcube4Compact 版本标题笔画更滑、白边更明显；纹理更清；
  SwinIR 版本质感略碎、但 halo 少。没有明显单向胜者。
  见 `compare_sfx2_swin_vs_hdcube_<stem>.png`、
  `crop_sfx2_swin_vs_hdcube_sword_title.png`、
  `crop_sfx2_swin_vs_hdcube_cmdj2_roof.png`。

## 3. 能直接 / 蒸馏 / 微调？

### A. 直接用：可以，且值得先做

* `HDcube4Compact` 已是可上传进 ComfyUI 的 4× 模型：0.60 s，0.62M
  参数，5.0 MB 权重，输出确定性。它比当前 raw→SwinIR-S 4× 干净得多。
* `SFX2 → HDcube4Compact` 直接产出 8×，实测 0.57–1.14 s，比同一
  SFX2→SwinIR 路径快约 2×，视觉效果同档。作为 4× 或 8× 后端可以
  直接当候选；如果它的质量通过你的眼检，可以先不改任何训练流程。
* 2×Compact 可以替换 scaleFX2 做第一段（尚未做完整 8× 和全部 states
  验证）。

### B. 把 HDcube 当 teacher 给 SwinIR 做蒸馏：可行，且是正确路线

* “with our few frames” 不是训练集。训练集应由**大范围的低清
  像素画/古早游戏纹理/UI/文字语料**组成；用 HDcube（4×，或先
  ScaleFX2 再 4× 得 8×）给每个低清图生成 pseudo-HR label。
  我们手头 308 个 state 只应作为**测试/验收集**，不要拿来训练。
* 先把 HDcube4Compact 固定为 teacher，得到 `(low-res input, teacher 8x)`；
  student 是官方 SwinIR-S ×4（4.17M，轻量配置）。用 Charbonnier/L1
  （可加 gradient/SSIM 小权重）训练 student 去拟合 teacher；**初始化
  用官方 SwinIR-S checkpoint**。
* 这属于 output-level knowledge distillation / pseudo-label supervised
  fine-tune，**不是“在 HDcube 权重上继续训练 SwinIR”**：HDcube
  4Compact 是 Real-ESRGAN Compact、DigitalCompact 是 DAT、
  Digital/3 是 RRDB ESRGAN；与 SwinIR 不同架构和不同 scale，权重
  不能互相加载。
* 还要注意：student SwinIR-S（4.17M）比 teacher HDcube4Compact
  （0.62M）**大 6.7 倍、慢约 2 倍**。所以如果目标只是“小、快、
  质量好”，直接部署 HDcube4Compact 可能比蒸馏 SwinIR 更合理；
  蒸馏的收益应是“把 teacher 的审美拉到我们可控的 SwinIR 结构上”，
  而不是模型压缩。
* Teacher 本身会带入它的 color drift（4Compact ~4–8/255，实际有的
  样本大），可能把草地颗粒/白边 halo 一起学进去。数据生成时要
  做质量筛选（色偏、伪影、文字可读性），必要时混合 Digital-A 做
  软标签或加入颜色约束。

### C. 微调 HDcube 本身：可以，但另起炉灶

许可允许 fine-tune HDcube4Compact（Real-ESRGAN Compact，0.62M）；
本任务中若想用它的架构，直接微调它比蒸馏到 SwinIR 更省（小 6 倍）。
但这还是需要一个可信 HR 目标；只能用更强 teacher（比如完整 HDcube4
或 ensemble）生成的标签，或者人工挑的参考。若坚持 SwinIR，就回到 B：
是蒸馏，不是 fine-tune HDcube 权重。

## 4. 推荐下一步（如果继续）

1. **不急着训练**：先把 `HDcube4Compact` 4× 和 `SFX2→HDcube4Compact`
   8× 在更多 CMDJ2 / SWORD 块上做视觉验收；如果通过，它可以直接
   做后端或 teacher。
2. 同时把 2×Compact 和 ScaleFX2 对 8× 全链路做 A/B；它可能直接
   替换 ScaleFX2。
3. 若仍要训练 SwinIR：先建立**外部语料**（CC0/可比许可的像素艺术、
   老游戏贴图/UI、文字截图；不要用我们 308 帧做训练）→ 用
   HDcube4Compact（最好研究拿到 full HDcube4）生成 teacher labels →
   在官方 SwinIR-S 上做蒸馏微调 → 用我们 308 帧和 11 个 route state
   作为 held-out 验收。
4. 只有在 B 的 held-out 质量明显超过直接 HDcube4Compact 时才值得
   上线；否则直接使用 HDcube4Compact 更小更快。
5. “强力模型加工的数据集”要保存 teacher、prompt/参数、输入/输出
   hash 和筛选规则，避免变成无法追溯的银标数据。

## 5. 本次产生的文件

* `run_hdcube_probe.py` / `analyze_hdcube_probe.py`
* `results/hdcube_probe/hdcube_probe.json` — 24 runs + determinism
* `results/hdcube_probe/analysis.json` — 5 个 4× 模型 vs nearest/bicubic/
  ScaleFX/raw SwinIR 的梯度与色偏
* `results/hdcube_probe/weights_sha256.json` — 6 个权重的 SHA256
* `results/hdcube_probe/outputs/` — 24 张模型输出 + repeat
* `results/hdcube_probe/compare_models_*.png` — 3×3 contact sheets
* `results/hdcube_probe/crop_models_*.png` — 1:1 细节图
* `results/hdcube_probe/sfx2_hdcube4compact/` — 4 张 8× 输出与 result.json
* `results/hdcube_probe/compare_sfx2_swin_vs_hdcube_*.png`,
  `crop_sfx2_swin_vs_hdcube_*.png`
* `compare_2x_stage_<stem>.png` — ScaleFX2 vs 2×Compact（目视对比）

## 块级替换 ScaleFX 的后续测试（2026-12-23）

在 12 个 CMDJ2 块 + 17 个 SWORD 块（10 全场景 + 7 alpha UI/文字/图标）
上直接比较 HDcube4Compact4× 与 ScaleFX4×：HDcube4Compact **不能全局替代**
ScaleFX——CMDJ2 有 5/12 个纹样/UI 块被抹平（grad 掉到 0.2–0.56×，
drift 升至 19–26）；SWORD 场景块大体可用但 drift 约翻倍；SWORD 浮层更锐
但偏色也明显。详见 `HDCUBE_BLOCK_PROBE.md` 和
`results/hdcube_block_probe/`。若使用，必须按 block 类型混合/选择后端，
不能简单替换全部 ScaleFX。
