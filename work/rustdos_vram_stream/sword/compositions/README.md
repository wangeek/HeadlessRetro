# 完整 HD 帧合成（Render Plan 下游）

`compose_batch.py` 用 `render_plan/` 的每像素最后 owner，从 HD registry 选择层，
按 owner mask 把每层的 **原生分辨率 owner 像素** 扩展为 9×9 像素格后放到 canvas。
它不按 occurrence 列表重放原始写入，因此不会把已被覆盖的像素重新画出来。

## 全量 batch 结果

- **330/330** 个 plan 状态各合成一张 **2880×1800** PNG（`frame_<icount>__<palette>.png`）
  与一个 manifest JSON。
- 232 个状态 `unowned_pixels==0`：完全由 owner 可见块/sequence HD 组成。
- 98 个状态 `unowned_pixels>0`（窗口早期）：
  - 用 stream 重建该状态 320×200 native frame；
  - 对整个 native frame 做 ScaleFX 9× 作为 **baseline**（唯一 30 个文件，按像素内容 hash 缓存）；
  - 用 owner mask 把 block/sequence HD 覆盖到 owned 像素上；unowned 像素保留 baseline。
- 每个状态校验 `pixels_checked_against_layer_source == 64000`、`mismatches == 0`；
  全量 330 张 × 64,000 像素共 21,120,000 个引用全部通过。参见
  `batch_validation.json`、`batch_index.jsonl`、`batch_summary.json`。

## 13.5s 最终帧的层

`frame_404999993__pal_96dadc741bd7.png` / `.json`：

1. `screen_sequences/hd9/seq_0baa9bed2264__pal_96dadc741bd7.png` → 18,612 px
2. `memory_assets/hd9/mb_c8273455ee9e__pal_96dadc741bd7.png` → 43,693 px
3. `memory_assets/hd9/mb_eb93c8e616da__pal_96dadc741bd7.png` → 1,612 px
4. `memory_assets/hd9/mb_c8a8921d9042__pal_96dadc741bd7.png` → 83 px（16×16 write8）

13.5s 帧无 baseline、全部由可见层组成；它在 batch 前后内容相同。

## 按需调色板 HD

批量合成需要“block 持续可见但调色板已变化”的 HD，因此 `compose_batch.py`
通过同一 HD 后端按需生成了额外的 `(variant_id, palette_id)` 渲染：
当前 `memory_assets/hd9` 与 `hd_renders.jsonl` 共 **175** 个（88 初始 + 87 按需）。
variant 身份、occurrence、render plan 均未改变；新行都在
`hd_renders_extra.jsonl`，随后并入 `hd_renders.jsonl`。
`screen_sequences/` 另有 27 个调色板的整屏 HD，独立放在其 `hd/` registry。

## 质量边界

- 早期 98 个状态的 baseline 是整帧 ScaleFX；owned 区域再叠独立 block HD。
  在块边界处可能看到与 baseline 的 ScaleFX 接缝/细点（早期状态的 176×144
  town block 在整帧 baseline 上叠放时已可见少量此现象）。这是“每块独立 HD +
  整帧 baseline”的已知代价，未做图像质量盲评。
- 232 个完整状态没有 baseline 混合，但也是按 block 拼的，不等于全帧再次
  ScaleFX 的最终画质最优方案；整帧 ScaleFX 仍可作对照 baseline。
- 当前合成只按 owner mask 贴 9×9 源像素格；alpha 只当作 0/255 的源可见性，
  未做 alpha 混合/kerning。`hd_renders.jsonl` 的 `quality_metrics` / `timing`
  字段仍为空，留给后续算法替换、质量调试和响应速度实验。
