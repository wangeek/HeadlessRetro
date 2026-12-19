# Render Plan：last-writer visibility resolver

这是 `memory_assets/` 资产目录的**派生物**，不是资产目录的一部分。
它只读 `sword_v13_vram.bin` 与 `memory_assets/{variants,occurrences}.jsonl`，
不修改 variant、occurrence、HD 文件，也不删除任何被覆盖的资产。

## 为什么单独一层

- `occurrences.jsonl` 是 provenance / 复用账本：同一个 block 每次被写出都记着，
  包括被后续写覆盖的那些。
- `render_plan/` 才是给 HD 合成用的优化后视图：对每个状态求每像素的最后写入者，
  避免按 occurrence 重新做冗余写入。
- 换 HD 算法、改质量、改响应速度，只需要换 HD registry / composer；
  `variant_id`、`occurrence_index` 和这里的所有引用都不变。

## 数据格式

`owners/<icount>.i16.z`：

```
zlib( i16 little-endian[64000] )
value = occurrence_index + 1   # 0 表示本 run 的目录没有覆盖到该像素
x = offset % 320, y = offset // 320
```

`plans.jsonl` 每个状态一行：

- `icount`, `time_ms_approx`, `state_index`, `palette_id`
- `owner_file`: 上述 owner map 的相对路径
- `visible_blocks`: 该状态下所有可见 owner（**包含从更早状态持续可见的块**）
  - `occurrence_index`, `variant_id`, `shape`, `width`, `height`
  - `visible_pixels`: owner map 中这个 occurrence 的像素数
  - `occurrence_covered_pixels`, `visible_ratio`, `dest_bbox`
- `state_input_mask_pixels`: 该状态自己的 occurrence 的 mask 像素和
- `state_surviving_pixels`: 其中最后仍可见的像素数
- `state_removed_pixels`: 被同状态后写覆盖的像素数
- `unowned_pixels`: 从窗口开始到该状态为止，尚无本目录 owner 的像素
  （窗口之前已画好的屏幕内容；到 `243000014` 起为 0）

## 本轮验证结果

- 330 个唯一状态有 plan；其中 274 个状态有 occurrence。
- 5,887,767 个 stream event 全部映射到 occurrence。
- 原始 mask 像素：1,785,705
- 同状态可见（去重后）：1,494,305
- 被同状态后写覆盖去掉：291,400（16.3185%）
- 16 个状态存在覆盖；最坏状态 1.97 倍
- 373 个 occurrence 中 352 个在自身状态至少有一个可见像素；21 个完全被覆盖。
  **这 21 个仍保留在 memory_assets 里**（资产目录不被优化删改的检查）。
- 最终状态 `404699994`：owned=64,000，unowned=0；
  可见 owner 20 个：rect 43,693 像素（68.3%）、linear 18,612（29.1%）、
  write8 1,695（2.6%）；和此前最后一次写入者统计完全一致。

## 注意

- `visible_blocks` 是“最终状态中的可见物主”，不是“这一帧只需按这些块再写一遍”
  的原始写指令。要渲染，只需要用 owner map 给每个块生成/裁剪 alpha；
  不允许又按 occurrence 顺序全量重放。
- `unowned_pixels` 仅表示目录窗口未覆盖；早期状态可以把 native frame 作为 baseline。
- 本 resolver 不依赖 HD 后端。HD 是否 ScaleFX、VTracer、别的模型都不影响它。
