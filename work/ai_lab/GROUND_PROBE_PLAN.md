# Ground probe：AI 提升地面质感的第一小步

## 起点

用一块**纯地面 patch**先把问题隔离出来，不用整张场景图。原因：

- 地面对比里最明显的“蠕虫感”来自 ScaleFX 把随机砂砾/抖动强行连成曲线；
- 纯 patch 不涉及牌坊/人物，一次输出就能判断是 texture prior 在起作用还是
  ControlNet 的构图漂移；
- 512×312 级别的小输入在 RTX 4060 8GB 上迭代快，不需要先碰 LoRA 训练。

我们现有 memory block 的 top variant `mb_d61f4daa2f53` 是 **176×144 的整块
town view**（含牌坊/人物），不是纯地面 Tile。从它的 native_rgba 中取
`x=112..175, y=98..136`（64×39）的连续地面矩形：

- `inputs/ground_probe/ground_raw_64x39.png`：原始低清地面
- `inputs/ground_probe/ground_nn8x_512x312.png`：**Nearest ×8**，绕过 ScaleFX
- `inputs/ground_probe/ground_scale_512x312.png`：ScaleFX 9× 后裁同一位置再缩回
  512×312（“蠕虫”对照）
- `inputs/ground_probe/A_B_inputs.png`：两张输入的并排图（左 raw NN，右 ScaleFX）

## 第一轮 A/B（先做这一轮，不要先加载 LoRA）

固定模型/采样器/种子，仅改变输入：

| | A：raw NN | B：ScaleFX |
|---|---|---|
| LoadImage | `ground_nn8x_512x312.png` | `ground_scale_512x312.png` |
| 条件 | ControlNet Tile | ControlNet Tile |
| 去噪 | 0.35 | 0.35 |
| CN strength | 0.8 | 0.8 |
| steps / cfg | 24 / 6.0 | 24 / 6.0 |
| sampler / scheduler | dpmpp_2m / karras | 同左 |
| seed | 12345 | 12345 |
| 模型 | `sd_xl_base_1.0.safetensors` | 同左 |
| VAE | SDXL checkpoint 自带 | 同左 |

- 只用 **Tile ControlNet**；地面没有值得保留的线稿，不用 Lineart。
- **先不上 style LoRA**：现有三个 LoRA 都是 pixel-art 风格，会把结果拉回像素风；
  这轮要测的是“原始低清地面 + tile prior”能不能冒出干净的手绘泥土/碎石。
- 先用 prompt-only。初始 prompt 草案：
  - 正：`reddish brown dry dirt ground, hand-painted 2D RPG terrain texture, fine sandy soil, scattered tiny pebbles and small grit, subtle earthy mottling, soft painted shading, top-down view, no objects`
  - 负：`worm, intestine, lava, molten, plastic, glossy clay, thick swirls, large veins, heavy noise, blurry, text, watermark, characters, buildings, grass, objects, border`
- 先跑 A/B 各一张；如果 A 明显更好，再围绕 A 扫
  denoise `0.25 / 0.35 / 0.45` 与 CN `0.6 / 0.8 / 1.0` 小网格。

## 成功标准（先看这 4 条）

1. **没有 ScaleFX 式蠕虫/熔岩/厚肠纹**；有细颗粒、砂砾和适度的不完美。
2. 颜色仍是原红棕土色，整体明暗/色调接近输入（不变成黄油/灰色石头）。
3. 没有凭空生成文字、建筑边缘、草、石头大物件；仍是一块可重复的地面。
4. 如果按 tile 使用，检查上下/左右 wrap 相接是否有明显亮线或接缝。

自动护栏可先做简单指标：与输入的低频颜色误差（缩到 32×32 后比较均值/色差）、
高频能量提升、wrap seam 误差；不急着引入 CLIP 分数。

## 如果这一轮成功

- 锁定 seed/参数，换成 960×980 的完整 wuxia scene，只对 **ground mask** 做同样
  的 raw→AI 处理，其他结构继续用 ScaleFX 层；
- 再进入「牌坊/瓦片/人物」：输入用 ScaleFX HD，挂 Tile（可加 Canny→Invert 的
  Lineart hint），denoise 0.30–0.35 + prompt；这时才评估风格 LoRA。
- 风格 LoRA 尚未选定：先不要凭模型名乱用 pixel-art LoRA；先用 prompt-only 得到
  texture baseline。
